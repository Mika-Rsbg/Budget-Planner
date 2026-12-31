import logging
import random
import sqlite3
import string
from datetime import date
from pathlib import Path
from typing import cast

import config
from core.database.connection import DatabaseConnection
from features.account.account_repository import add_account
from gui.app.basewindow import BaseWindow
from gui.pages.account.name_input_page import NameInputDialog

logger = logging.getLogger(__name__)


class Error(Exception):
    """General exception class for database errors."""


class NoChangesDetectedError(Exception):
    """Exception raised when no changes are detected during an update."""


class RecordTooOldError(Exception):
    """Exception raised when the record date is too old."""


def update_account(
    account_id: int,
    new_values: list[str | float],
    db_path: Path = config.Database.PATH,
) -> None:
    """
    Edits an account in the database after verifying that at least one of the
    values is different from the current database values.
    A successful edit commits the shared connection. A failed edit leaves
    earlier changes in a pending transaction for the caller to resolve.

    Args:
        account_id (int): Account ID of the account to edit.
        new_values (List[str]): List of new values for the columns in the order
            [new_WidgetPosition, new_AccountName, new_AccountNumber,
            new_AccountBalance, new_AccountDifference, new_RecordDate,
            newChangeDate]. If an element is an empty string (""),
            that column will not be updated.
        db_path (Path): Path to the SQLite database file.
    Raises:
        Error: If the values or account ID are invalid or the write fails.
        NoChangesDetectedError: If no supplied value has changed.
        RecordTooOldError: If a supplied record date predates the current one.
    """
    # TODO: adapt datetime.date data typ for date
    # Define the column names corresponding to the new values.
    columns = [
        "i8_WidgetPosition",
        "str_AccountName",
        "str_AccountNumber",
        "real_AccountBalance",
        "real_AccountDifference",
        "str_RecordDate",
        "str_ChangeDate",
    ]

    if len(columns) != len(new_values):
        logger.error(
            "Wrong number of new values provided."
            f"Expected {len(columns)}, got {len(new_values)}."
        )
        raise Error(
            "Wrong number of new values provided.",
            f"Expected {len(columns)}, got {len(new_values)}.",
        )

    try:
        conn = DatabaseConnection.get_connection(db_path)
        cursor = DatabaseConnection.get_cursor(db_path)
        # Fetch the current record for comparison
        cursor.execute(
            f"SELECT {', '.join(columns)} FROM "
            "tbl_Account WHERE i8_AccountID = ?",
            (account_id,),
        )
        current_record = cursor.fetchone()
        logger.debug("Current record fetched successfully.")
        # Check if the new record date is older than the current record date
        if current_record is not None:
            new_record_date = new_values[5]
            if (
                new_record_date != ""
                and current_record[5] is not None
                and new_record_date < current_record[5]
            ):
                logger.debug(
                    "New record date is older than the one in the database."
                )
                raise RecordTooOldError(
                    "New record date is older than the one in the database."
                )
        else:
            logger.exception("No account found with the given ID.")
            raise Error("No account found with the given ID.")
    except sqlite3.Error as e:
        logger.exception("Error fetching current account data:")
        raise Error(f"Error fetching current account data: {e}")

    # Build the SET part of the SQL query dynamically only for changed values.
    updates: list[str] = []
    parameters: list[str | int | float] = []
    for col, new_val, current_val in zip(columns, new_values, current_record):
        if new_val != "":
            try:
                if new_val != current_val:
                    updates.append(f"{col} = ?")
                    parameters.append(new_val)
            except TypeError:
                logger.exception(
                    f"TypeError: Cannot compare {col} with value {new_val}."
                )
                raise Error(
                    f"TypeError: Cannot compare {col} with value {new_val}."
                )
    if not updates:
        logger.debug("No changes detected, update aborted.")
        raise NoChangesDetectedError("No changes detected, update aborted.")

    query = (
        f"UPDATE tbl_Account SET {', '.join(updates)} WHERE i8_AccountID = ?"
    )
    parameters.append(cast(int, account_id))

    try:
        # A previous operation can leave the shared connection in a
        # transaction. Protect that work if either UPDATE or COMMIT fails.
        pending = conn.in_transaction
        if pending:
            cursor.execute("SAVEPOINT account_edit")
        try:
            cursor.execute(query, parameters)
            conn.commit()
        except sqlite3.Error:
            if not pending:
                conn.rollback()
            elif conn.in_transaction:
                cursor.execute("ROLLBACK TO account_edit")
                cursor.execute("RELEASE account_edit")
            raise
        logger.debug(f"Account with ID {account_id} updated successfully.")
    except sqlite3.Error as e:
        logger.exception("Error editing account:")
        raise Error(f"Error editing account: {e}")
    finally:
        DatabaseConnection.close_cursor()


def shift_widget_positions(
    account_id: int,
    old_pos: int,
    new_pos: int,
    db_path: Path = config.Database.PATH,
) -> None:
    """
    Shifts the widget positions of accounts in the database to make room
    for a new account or to reorder existing accounts.

    Args:
        account_id (int): The ID of the account
            whose position is being changed.
        old_pos (int): The current position of the account to be moved.
        new_pos (int): The new position for the account.
        db_path (Path): Path to the SQLite database file.

    Raises:
        Error: If the old position is invalid or if any database error occurs.
        NoChangesDetectedError: If the old position is the same as the new
            position, indicating no changes are needed.
    """
    if old_pos is None or new_pos is None:
        logger.error("Both old_pos and new_pos must be provided.")
        raise Error("Both old_pos and new_pos must be provided.")

    conn = DatabaseConnection.get_connection(db_path)
    cursor = DatabaseConnection.get_cursor(db_path)

    try:
        # Check if the old and new positions are similar
        if old_pos == new_pos:
            logger.warning("Old position is the same as new position.")
            raise NoChangesDetectedError(
                "No changes detected, update aborted."
            )
        else:
            # Get the current widget position of the account
            cursor.execute(
                "SELECT i8_WidgetPosition FROM tbl_Account "
                "WHERE i8_AccountID = ?",
                (account_id,),
            )
            temp_current_postion = cursor.fetchall()
            logger.debug(
                "Positon in database before change: "
                f"{temp_current_postion[0][0]}"
            )
            if temp_current_postion[0][0] == new_pos:
                logger.warning("New position is the same as current position.")
                raise NoChangesDetectedError(
                    "No changes detected, update aborted."
                )
            if temp_current_postion[0][0] != old_pos:
                # raise Error("The current position of the account does not "
                #             "match the provided old position.")
                old_pos = temp_current_postion[0][0]
                logger.debug(
                    f"Old position updated to current position: {old_pos}"
                )
        # Temporarily offset the positions of the accounts
        cursor.execute(
            """
            UPDATE tbl_Account
            SET i8_WidgetPosition = -i8_WidgetPosition - 1000
            WHERE i8_WidgetPosition BETWEEN ? AND ?
            """,
            (min(old_pos, new_pos), max(old_pos, new_pos)),
        )

        if new_pos < old_pos:
            # Moves up -> everything in between +1
            cursor.execute(
                """
                UPDATE tbl_Account
                SET i8_WidgetPosition = -i8_WidgetPosition - 1000 + 1
                WHERE i8_WidgetPosition BETWEEN -? - 1000 AND -? - 1000
                """,
                (old_pos - 1, new_pos),
            )
        elif new_pos > old_pos:
            # Moves down -> everything in between -1
            cursor.execute(
                """
                UPDATE tbl_Account
                SET i8_WidgetPosition = -i8_WidgetPosition - 1000 - 1
                WHERE i8_WidgetPosition BETWEEN -? - 1000 AND -? - 1000
                """,
                (new_pos, old_pos + 1),
            )

        # Set the new position for the account
        cursor.execute(
            """
            UPDATE tbl_Account
            SET i8_WidgetPosition = ?
            WHERE i8_WidgetPosition = -? - 1000
            """,
            (new_pos, old_pos),
        )
        logger.debug("Widget positions shifted successfully.")
    except sqlite3.IntegrityError as e:
        logger.exception("IntegrityError:")
        raise Error(f"IntegrityError: {e}")
    except sqlite3.Error as e:
        logger.exception("Error shifting widget positions:")
        raise Error(f"Error shifting widget positions: {e}")
    finally:
        conn.commit()
        DatabaseConnection.close_cursor()


def add_account_mt940(
    number: str,
    master: BaseWindow,
    name: str | None = None,
    balance: float | None = None,
    difference: float | None = None,
    record_date: date = date(1900, 1, 1),
    db_path: Path = config.Database.PATH,
) -> None:
    # FIXME: remove default None
    # TODO: adapt a new ImportAccount datatyp
    # TODO: remove record_date default
    """
    Adds a new account to the database, is used for MT940 import.
    If the name is not provided, it prompts the user to input a name.

    Args:
        number (str): Number of the account.
        master (Basewindow): The parent Tkinter window for the dialog.
        name (str, Optional): Name of the account.
        balance (float, Optional): Balance of the account.
        difference (float, Optional): Difference of the account.
        record_date (date): Date of the record as datetime.date().
        db_path (Path, Optional): Path to the SQLite database file.
    Raises:
        Error: If the account number is not provided or if any database error
               occurs.
    """
    if name is None:
        logger.info("Get name of the new account. To add the new account.")
        dialog = NameInputDialog(master, number=number)
        master.wait_window(dialog)
        name = dialog.name
        if not name:
            logger.debug("No name provided. Generating random name.")
            name = "".join(random.choices(string.ascii_letters, k=8))
            logger.debug(f"Random name generated: {name}")
    if number is None:
        logger.error("add_account_mt940: Account number is required.")
        raise Error("add_account_mt940: Account number is required.")
    if balance is None:
        logger.debug("No balance provided. Setting balance to 0.0.")
        balance = 0.0
    if difference is None:
        logger.debug("No difference provided. Setting difference to 0.0.")
        difference = 0.0
    add_account(
        db_path=db_path,
        name=name,
        number=number,
        balance=balance,
        difference=difference,
        record_date=record_date,
    )
