"""Account edits against the application schema without opening a window."""

import sqlite3
from dataclasses import replace
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from core.database.connection import DatabaseConnection
from core.database.schema import create_database
from features.account import account_repository, account_service
from gui.pages.account import accountpage


class AccountEditTests(TestCase):
    def setUp(self) -> None:
        self.enterContext(patch.object(DatabaseConnection, "_instance", None))
        self.enterContext(patch.object(DatabaseConnection, "_cursor", None))
        self.get_date = self.enterContext(
            patch.object(
                accountpage, "get_iso_date", return_value="2025-04-01"
            )
        )
        folder = self.enterContext(TemporaryDirectory())
        path = Path(folder) / "accounts.sqlite"
        self.addCleanup(DatabaseConnection.close_connection)
        create_database(path)
        self.db = DatabaseConnection.get_connection(path)
        self.db.execute("PRAGMA busy_timeout = 0")
        self.db.execute("PRAGMA journal_mode = DELETE")
        self.other = sqlite3.connect(path, timeout=0)
        self.addCleanup(self.other.close)
        account_repository.add_account(
            "Savings",
            "001",
            42.5,
            -2.5,
            record_date=date(2025, 3, 6),
            position=7,
            change_date=date(2025, 3, 7),
        )
        (self.account,) = account_repository.get_account_data()

    def _edit_page(self) -> accountpage.AccountPage:
        with (
            patch.object(
                accountpage.BaseToplevelWindow, "__init__", return_value=None
            ),
            patch.object(accountpage, "ttk") as ttk,
        ):
            ttk.Entry.side_effect = lambda *args, **kwargs: Mock()
            page = accountpage.AccountPage(Mock())
            page.main_frame = Mock()
            page.init_ui()
        page.account_selection_combobox.get.return_value = "Savings"
        page.on_account_selected()
        page.account_name_entry.get.return_value = "Holiday"
        page.account_number_entry.get.return_value = "001"
        page.account_balance_entry.get.return_value = "42.5"
        page.account_difference_entry.get.return_value = "-2.5"
        page.show_message = Mock()
        return page

    def test_rename_preserves_position_and_record_date(self) -> None:
        page = self._edit_page()
        page.save_action()

        self.get_date.assert_called_once_with(today=True)
        expected = replace(
            self.account, name="Holiday", change_date=date(2025, 4, 1)
        )
        self.assertEqual(account_repository.get_account_data(), [expected])
        self.assertEqual(page.account_data_dict["Holiday"], self.account.id)
        self.assertNotIn("Savings", page.account_data_dict)
        page.account_selection_combobox.__setitem__.assert_called_with(
            "values", ["Bitte wählen...", "Holiday"]
        )
        page.account_selection_combobox.set.assert_called_once_with("Holiday")

    def test_rename_keeps_changes_from_a_second_form(self) -> None:
        page = self._edit_page()
        other = self._edit_page()
        other.account_name_entry.get.return_value = "Savings"
        other.account_number_entry.get.return_value = "009"
        other.account_balance_entry.get.return_value = "10"
        other.account_difference_entry.get.return_value = "6.8"
        other.save_action()
        (updated,) = account_repository.get_account_data()
        self.assertEqual(updated.balance, 10.0)
        page.save_action()
        self.assertEqual(
            account_repository.get_account_data(),
            [replace(updated, name="Holiday")],
        )
        page.account_number_entry.insert.assert_called_with(0, "009")
        page.account_balance_entry.insert.assert_called_with(0, "10.0")
        page.account_difference_entry.insert.assert_called_with(0, "6.8")

    def test_rename_after_a_balance_update_and_edit_again(self) -> None:
        page = self._edit_page()
        account_service.update_account(
            self.account.id, [9, "", "", 10.0, 6.8, "2025-03-10", ""]
        )
        page.save_action()
        (saved,) = account_repository.get_account_data()
        self.assertEqual(saved.name, "Holiday")
        self.assertEqual((saved.balance, saved.difference), (10.0, 6.8))
        self.assertEqual(saved.record_date, date(2025, 3, 10))
        self.assertEqual(saved.widget_position, 9)
        page.account_balance_entry.insert.assert_called_with(0, "10.0")

        # Changing back to the first balance must count as a new edit.
        page.account_selection_combobox.get.return_value = "Holiday"
        page.account_balance_entry.get.return_value = "42.5"
        page.account_difference_entry.get.return_value = "6.8"
        page.save_action()
        self.assertEqual(
            account_repository.get_account_data(),
            [replace(saved, balance=42.5)],
        )

    def test_reusing_a_deleted_name_keeps_the_selected_id(self) -> None:
        account_repository.add_account("Holiday", "002", 0.0, 0.0)
        page = self._edit_page()
        account_repository.delete_account(2)
        page.save_action()
        self.assertEqual(page.account_data_dict["Holiday"], self.account.id)
        page.account_selection_combobox.get.return_value = "Holiday"
        page.account_name_entry.get.return_value = "Travel"
        page.save_action()
        page.show_message.assert_not_called()
        self.assertEqual(self._names(self.other), ["Travel"])
        self.assertEqual(page.account_data_dict["Travel"], self.account.id)

    def test_saving_the_rename_twice_is_a_noop(self) -> None:
        page = self._edit_page()
        page.save_action()
        page.account_selection_combobox.get.return_value = "Holiday"
        page.save_action()
        page.show_message.assert_not_called()
        page.account_selection_combobox.set.assert_called_once_with("Holiday")

    def test_unchanged_save_preserves_an_earlier_change_date(self) -> None:
        page = self._edit_page()
        page.account_name_entry.get.return_value = "Savings"
        before = self.db.total_changes
        page.save_action()
        page.show_message.assert_not_called()
        self.assertEqual(self.db.total_changes, before)
        self.assertEqual(account_repository.get_account_data(), [self.account])

    def _names(self, db: sqlite3.Connection) -> list[str]:
        query = "SELECT str_AccountName FROM tbl_Account ORDER BY i8_AccountID"
        return [row[0] for row in db.execute(query)]

    def test_duplicate_name_or_number_releases_write_lock(self) -> None:
        account_repository.add_account("Other", "002", 0.0, 0.0)
        before = account_repository.get_account_data()
        for name, number in (("Other", "001"), ("Holiday", "002")):
            with self.subTest(name=name, number=number):
                page = self._edit_page()
                page.account_name_entry.get.return_value = name
                page.account_number_entry.get.return_value = number
                with self.assertLogs(account_service.logger, "ERROR"):
                    page.save_action()

                page.show_message.assert_called_once()
                page.account_selection_combobox.set.assert_not_called()
                self.assertEqual(page.account_data_dict["Savings"], 1)
                self.assertFalse(self.db.in_transaction)
                self.assertEqual(account_repository.get_account_data(), before)
                self.assertEqual(self._names(self.other), ["Savings", "Other"])
                self.other.execute("BEGIN IMMEDIATE")
                self.other.rollback()

    def _block_commit(self, page: accountpage.AccountPage) -> None:
        # A read lock allows UPDATE but prevents COMMIT in rollback mode.
        self.other.execute("BEGIN")
        before = self._names(self.other)
        with self.assertLogs(account_service.logger, "ERROR"):
            page.save_action()
        page.show_message.assert_called_once()
        page.account_selection_combobox.set.assert_not_called()
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self._names(self.db), before)
        self.assertEqual(self._names(self.other), before)
        self.other.rollback()

    def test_failed_commit_allows_retrying_the_same_rename(self) -> None:
        page = self._edit_page()
        self._block_commit(page)
        self.assertEqual(account_repository.get_account_data(), [self.account])
        page.save_action()
        page.account_selection_combobox.set.assert_called_once_with("Holiday")
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self._names(self.other), ["Holiday"])

    def test_another_save_cannot_commit_the_failed_rename(self) -> None:
        account_repository.add_account("Other", "002", 0.0, 0.0)
        self._block_commit(self._edit_page())
        account_service.update_account(
            2, ["", "Renamed", "", "", "", "", ""]
        )
        self.assertEqual(self._names(self.other), ["Savings", "Renamed"])

    def test_failed_update_preserves_earlier_uncommitted_changes(self) -> None:
        account_repository.add_account("Other", "002", 0.0, 0.0)
        self.db.execute(
            "UPDATE tbl_Account SET str_AccountName = 'Pending' "
            "WHERE i8_AccountID = 2"
        )
        with self.assertLogs(account_service.logger, "ERROR"):
            with self.assertRaises(account_service.Error):
                account_service.update_account(
                    1, ["", "Pending", "", "", "", "", ""]
                )
        self.assertTrue(self.db.in_transaction)
        self.assertEqual(self._names(self.db), ["Savings", "Pending"])
        self.assertEqual(self._names(self.other), ["Savings", "Other"])
        self.db.rollback()
        self.assertEqual(self._names(self.db), ["Savings", "Other"])

    def test_failed_commit_rolls_back_only_this_edit(self) -> None:
        account_repository.add_account("Other", "002", 0.0, 0.0)
        self.other.execute("BEGIN")
        self.assertEqual(self._names(self.other), ["Savings", "Other"])
        self.db.execute(
            "UPDATE tbl_Account SET str_AccountName = 'Pending' "
            "WHERE i8_AccountID = 2"
        )
        with self.assertLogs(account_service.logger, "ERROR"):
            with self.assertRaises(account_service.Error):
                account_service.update_account(
                    1, ["", "Holiday", "", "", "", "", ""]
                )
        self.assertTrue(self.db.in_transaction)
        self.assertEqual(self._names(self.db), ["Savings", "Pending"])
        self.other.rollback()
        self.db.commit()
        self.assertEqual(self._names(self.other), ["Savings", "Pending"])

    def test_success_still_commits_a_pending_transaction(self) -> None:
        account_repository.add_account("Other", "002", 0.0, 0.0)
        self.db.execute(
            "UPDATE tbl_Account SET str_AccountName = 'Pending' "
            "WHERE i8_AccountID = 2"
        )
        account_service.update_account(
            1, ["", "Holiday", "", "", "", "", ""]
        )
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self._names(self.other), ["Holiday", "Pending"])

    def test_rename_is_persisted_after_a_failed_add(self) -> None:
        page = self._edit_page()
        with self.assertLogs(account_repository.logger, "ERROR"):
            with self.assertRaises(account_repository.Error):
                page.new_action()  # Number 001 is already in use.
        page.save_action()
        page.show_message.assert_not_called()
        page.account_selection_combobox.set.assert_called_once_with("Holiday")
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self._names(self.other), ["Holiday"])
        DatabaseConnection.close_connection()
        self.assertEqual(self._names(self.other), ["Holiday"])

    def test_placeholder_is_not_an_account(self) -> None:
        page = self._edit_page()
        page.account_selection_combobox.get.return_value = "Bitte wählen..."
        page.save_action()
        page.show_message.assert_called_once_with("Bitte Konto auswählen.")
        self.assertEqual(account_repository.get_account_data(), [self.account])

    def test_rejects_the_selection_prompt_as_a_name(self) -> None:
        page = self._edit_page()
        page.account_name_entry.get.return_value = "Bitte wählen..."
        page.save_action()
        page.show_message.assert_called_once()
        page.account_selection_combobox.set.assert_not_called()
        self.assertEqual(account_repository.get_account_data(), [self.account])

    def test_rejects_nonfinite_amounts_before_writing(self) -> None:
        for field in ("account_balance_entry", "account_difference_entry"):
            for value in ("nan", "inf", "-inf", "1e400"):
                with self.subTest(field=field, value=value):
                    page = self._edit_page()
                    getattr(page, field).get.return_value = value
                    page.save_action()
                    page.show_message.assert_called_once()
                    page.account_selection_combobox.set.assert_not_called()
                    self.assertEqual(
                        account_repository.get_account_data(), [self.account]
                    )

    def test_omitted_record_date_leaves_both_dates_alone(self) -> None:
        account_service.update_account(
            self.account.id, ["", "Holiday", "", "", "", "", ""]
        )
        expected = replace(self.account, name="Holiday")
        self.assertEqual(account_repository.get_account_data(), [expected])

    def test_older_record_still_rejects_the_entire_update(self) -> None:
        with self.assertRaises(account_service.RecordTooOldError):
            account_service.update_account(
                self.account.id, ["", "", "", 10.0, 1.0, "2025-03-05", ""]
            )
        self.assertEqual(account_repository.get_account_data(), [self.account])

    def test_newer_record_can_still_update_the_balance(self) -> None:
        account_service.update_account(
            self.account.id, ["", "", "", 0.0, -42.5, "2025-03-08", ""]
        )
        expected = replace(
            self.account,
            balance=0.0,
            difference=-42.5,
            record_date=date(2025, 3, 8),
        )
        self.assertEqual(account_repository.get_account_data(), [expected])
