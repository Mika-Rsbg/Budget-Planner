import sqlite3
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from core.database.connection import DatabaseConnection
from core.database.schema import create_database
from features.transaction import transaction_repository as repository
from models.transaction.entity import Transaction


class TransactionLookupTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.addCleanup(DatabaseConnection.close_connection)
        self.path = Path(temp.name) / "test.db"
        create_database(self.path)
        self.db = DatabaseConnection.get_connection(self.path)
        self.db.executescript(
            """
            INSERT INTO tbl_Account (
                i8_AccountID, i8_WidgetPosition, str_AccountName,
                str_AccountNumber
            ) VALUES (7, 1, 'Test', 'TEST');
            INSERT INTO tbl_Counterparty (
                i8_CounterpartyID, str_CounterpartyName, str_CounterpartyNumber
            ) VALUES (5, 'Shop', 'SHOP');
            INSERT INTO tbl_Transaction (
                i8_TransactionID, i8_AccountID, str_Date, str_Bookingdate,
                i8_TransactionTypeID, real_Amount, str_Purpose,
                i8_CounterpartyID, i8_CategoryID, str_UserComments,
                str_DisplayedName
            ) VALUES
                (3, 7, '2025-01-01', '2025-01-01', 1, 1.0, 'Other',
                 NULL, 0, NULL, NULL),
                (9, 7, '2025-01-02', '2025-01-03', 1, -4.25, 'Coffee',
                 5, 2, 'Note', 'Cafe');
            """
        )

    def test_fetches_only_the_requested_row(self) -> None:
        fetched = []

        def track_row(cursor: sqlite3.Cursor, row: tuple) -> tuple:
            fetched.append(row[0])
            return row

        self.db.row_factory = track_row
        transaction = repository.get_transaction_by_id(9, self.path)
        self.assertEqual(
            transaction,
            Transaction(
                transaction_id=9,
                account_id=7,
                date=date(2025, 1, 2),
                booking_date=date(2025, 1, 3),
                transaction_type_id=1,
                amount=-4.25,
                purpose="Coffee",
                counterparty_id=5,
                category_id=2,
                user_comments="Note",
                displayed_name="Cafe",
            ),
        )
        self.assertEqual(fetched, [9])
        self.assertIsNone(repository.get_transaction_by_id(8, self.path))
        self.assertEqual(fetched, [9])

    def test_lookup_respects_id_boundaries_and_types(self) -> None:
        for key in (-(2**63), 2**63 - 1):
            self.db.execute(
                "UPDATE tbl_Transaction SET i8_TransactionID = ? "
                "WHERE str_Purpose = 'Other'",
                (key,),
            )
            result = repository.get_transaction_by_id(key, self.path)
            self.assertIsNotNone(result)
            self.assertEqual(result.transaction_id, key)
        for missing in (-(2**63) - 1, 2**63, "9"):
            with self.subTest(missing=missing):
                self.assertIsNone(
                    repository.get_transaction_by_id(missing, self.path)
                )

    def test_list_and_lookup_preserve_nullable_fields(self) -> None:
        rows = repository.get_transaction_data(self.path)
        self.assertCountEqual([row.transaction_id for row in rows], [3, 9])
        transaction = repository.get_transaction_by_id(3, self.path)
        self.assertIsNotNone(transaction)
        self.assertIn(transaction, rows)
        self.assertIsNone(transaction.counterparty_id)
        self.assertIsNone(transaction.user_comments)
        self.assertIsNone(transaction.displayed_name)

    def test_only_converts_dates_for_matching_transactions(self) -> None:
        self.db.execute(
            "UPDATE tbl_Transaction SET str_Date = 'bad' "
            "WHERE i8_TransactionID = 3"
        )
        self.assertIsNotNone(repository.get_transaction_by_id(9, self.path))
        self.assertIsNone(repository.get_transaction_by_id(8, self.path))
        with self.assertRaises(ValueError):
            repository.get_transaction_by_id(3, self.path)
        with self.assertRaises(ValueError):
            repository.get_transaction_data(self.path)

    def test_query_error_closes_the_cursor(self) -> None:
        self.db.execute("DROP TABLE tbl_Transaction")
        cursor = DatabaseConnection.get_cursor(self.path)
        with self.assertLogs(repository.logger, level="ERROR"):
            with self.assertRaisesRegex(repository.Error, "Error querying"):
                repository.get_transaction_by_id(9, self.path)
        with self.assertRaises(sqlite3.ProgrammingError):
            cursor.execute("SELECT 1")
