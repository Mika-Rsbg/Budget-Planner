from __future__ import annotations

import copy
import logging
import tkinter as tk
from tkinter import ttk

import tksheet

from features.category.category_repository import get_category_data
from features.category.service import (
    get_category_id_name_mapping,
    get_category_name_id_mapping,
    get_category_names,
)
from features.category_rule.category_rule_repository import (
    add_category_rule,
    edit_category_rule,
    get_category_rule_data,
)
from features.importer.formater.table_config import TRANSACTION_TABLE_COLUMNS
from features.importer.formater.table_formater import format_data
from features.importer.transaction_query.evaluator import evaluate
from features.importer.transaction_query.parser import (
    parse_draft,
    parse_object,
    parse_string,
)
from gui.app.basetoplevelwindow import BaseToplevelWindow
from gui.app.basewindow import BaseWindow
from models.category_rule.entity import CategoryRule
from models.category_rule.query import (
    DatePartOperator,
    DateRangeOperator,
    LogicalOperator,
    Query,
    QueryCondition,
    QueryDatePartCondition,
    QueryDateRangeCondition,
    QueryDraft,
    QueryGroup,
    QueryOperator,
    QueryValue,
)
from models.category_rule.query_fields import (
    FIELD_OPERATORS,
    QUERY_FIELDS,
    QueryFieldType,
)
from models.transaction.import_view import TransactionImportView

logger = logging.getLogger(__name__)


class CategoryRulePage(BaseToplevelWindow):
    """Fenster zur Auswahl, Anzeige und Prüfung einer Kategorie-Regel.

    Die öffentlichen Argumente des ursprünglichen Fensters bleiben erhalten.
    Regeln werden aktuell aus ``example_rule`` bereitgestellt; Persistenz ist
    noch nicht implementiert.
    """

    def __init__(
        self,
        master: BaseWindow,
        transactions_by_view_id: dict[int, TransactionImportView],
        plugin_scope: str = "automationdetails",
        title: str = "Kategorie Zuordnungsregel für "
        "Transaktionsimport verwalten",
        geometry: str = "1500x844",
        selected_rule: CategoryRule | None = None,
        editing_mode: bool = True,
    ) -> None:
        self.editing_mode = editing_mode

        if not self.editing_mode:
            selected_rule = CategoryRule(
                id=-1,
                name="",
                priority=1,
                enabled=True,
                category_id=0,
                rule_expression="",
            )

        self.transactions_by_view_id = transactions_by_view_id
        self.sheet_header = [
            column.header for column in TRANSACTION_TABLE_COLUMNS
        ]
        self.sheet_data = format_data([], TRANSACTION_TABLE_COLUMNS)

        self._load_categories()
        self._load_rules()

        self.selected_rule = selected_rule or self.rules[0]
        self.rule_in_entries = copy.deepcopy(self.selected_rule)
        self.selected_rule_index = self._rule_index(self.rule_in_entries)
        self.rule_name = self.rule_in_entries.name
        self.priority = self.rule_in_entries.priority
        self.enabled = tk.BooleanVar(value=self.rule_in_entries.enabled)
        self.category_id = self.rule_in_entries.category_id
        self.query = self._rule_query(self.rule_in_entries)
        self.rule = self.rule_in_entries.rule_expression

        super().__init__(
            master, plugin_scope, title, geometry, fullscreen=False
        )

    def _load_categories(self) -> None:
        """Lädt Kategorienamen und beide Richtungen der ID-Zuordnung."""
        self.category_data = get_category_data()
        self.category_names = get_category_names(self.category_data)
        self.category_id_to_name = get_category_id_name_mapping(
            self.category_data
        )
        self.category_name_to_id = get_category_name_id_mapping(
            self.category_data
        )

    def _load_rules(self) -> None:
        """Initialisiert die derzeit verfügbaren Beispielregeln."""
        self.rules: list[CategoryRule] = get_category_rule_data()
        self.rule_names = [rule.name for rule in self.rules]
        self.rule_id_by_name = {rule.name: rule.id for rule in self.rules}
        self.rule_by_id = {rule.id: rule for rule in self.rules}

    @staticmethod
    def _rule_query(rule: CategoryRule) -> Query | None:
        """Liefert den Query-Text; ältere Modelle können ``None`` enthalten."""
        return getattr(rule, "query", None)

    def _rule_index(self, rule: CategoryRule) -> int:
        """Ermittelt die Anzeigeposition anhand der ID, nicht des Namens."""
        for index, candidate in enumerate(self.rules):
            if candidate.id == rule.id:
                return index
        return 0

    def _refresh_selection(
        self, reload: bool = True, overwrite: bool = False
    ) -> None:
        """Überträgt die ausgewählte Regel in die sichtbaren Eingabefelder."""
        rule_name = self.rule_selector.get()
        rule_id = self.rule_id_by_name.get(rule_name)
        if rule_id is not None:
            rule = self.rule_by_id.get(rule_id)
        else:
            rule_id = -1
            rule = None
        if rule is None and self.editing_mode:
            logger.warning("Unbekannte Regel ausgewählt: %r", rule_name)
            return

        if rule:
            self.selected_rule = rule
            self.selected_rule_index = self._rule_index(rule)

        if overwrite and rule:
            self.rule_in_entries = copy.deepcopy(rule)

        self.rule_name = self.rule_in_entries.name
        self.priority = self.rule_in_entries.priority
        self.enabled.set(bool(self.rule_in_entries.enabled))
        self.category_id = self.rule_in_entries.category_id
        self.query = self._rule_query(self.rule_in_entries)
        self.rule = self.rule_in_entries.rule_expression

        if hasattr(self, "rule_name_entry"):
            self._set_entry(self.rule_name_entry, self.rule_name)
            self._set_entry(self.priority_entry, str(self.priority))
            self._set_entry(self.rule_id_entry, str(rule_id), readonly=True)
            self._set_entry(self.query_entry, self.rule)
            self._show_category_id()
            category_name = self.category_id_to_name.get(self.category_id, "")
            self.category_selector.set(category_name)
        if reload:
            self.sheet_header = [
                column.header for column in TRANSACTION_TABLE_COLUMNS
            ]
            self.sheet_data = format_data([], TRANSACTION_TABLE_COLUMNS)
            self.reload()

    @staticmethod
    def _set_entry(
        entry: ttk.Entry, value: str, *, readonly: bool = False
    ) -> None:
        """Ersetzt den Inhalt eines Entry-Feldes, auch wenn es readonly ist."""
        if readonly:
            entry.configure(state="normal")
        entry.delete(0, tk.END)
        entry.insert(0, value)
        if readonly:
            entry.configure(state="readonly")

    # --------------------------------------------------------------- callbacks

    def _category_selected(self, _event: tk.Event | None = None) -> None:
        """Aktualisiert die Kategorie-ID passend
        zum gewählten Kategorienamen."""
        category_name = self.category_selector.get()
        category_id = self.category_name_to_id.get(category_name)
        if category_id is None:
            return
        self.category_id = category_id
        self._show_category_id()

    def _show_category_id(self) -> None:
        """Zeigt die aktuell gewählte Kategorie-ID
        im schreibgeschützten Feld."""
        self._set_entry(
            self.category_id_entry,
            str(self.category_id) if self.category_id is not None else "",
            readonly=True,
        )

    def _filter_categories(self, event: tk.Event) -> None:
        """Filtert die Combobox während der Eingabe,
        ohne Auswahl zu verlieren."""
        search_text = self.category_selector.get().casefold()
        filtered = [
            name
            for name in self.category_names
            if search_text in name.casefold()
        ]
        self.category_selector.configure(values=filtered)
        # Alt-Down öffnet die Ergebnisliste; ein fehlendes Binding-Event ist
        # kein Fehler und darf die Texteingabe nicht unterbrechen.
        try:
            event.widget.event_generate("<Alt-Down>")
        except tk.TclError:
            logger.debug("Combobox-Liste konnte nicht geöffnet werden")

    def _get_rule_from_entries(self) -> None:
        self.rule_in_entries.name = self.rule_name_entry.get()
        self.rule_in_entries.priority = int(self.priority_entry.get())
        self.rule_in_entries.enabled = self.enabled.get()
        self.rule_in_entries.category_id = int(self.category_id_entry.get())
        self.rule_in_entries.rule_expression = self.query_entry.get()
        self.rule_in_entries.query = parse_string(
            self.rule_in_entries.rule_expression
        )

    def _refresh_query_tree(self) -> None:
        self.query_tree.delete(*self.query_tree.get_children())
        self.query_nodes: dict[str, Query | QueryDraft] = {}

        if self.query is None:
            return

        self._insert_query_node("", self.query)

    def _insert_query_node(self, parent: str, node: Query) -> None:
        if isinstance(node, QueryGroup):
            text = node.operator.value + "-Gruppe"
            open = parent == ""
            item_id = self.query_tree.insert(
                parent,
                "end",
                text=text,
                tags=("group",),
                open=open,
            )

            self.query_nodes[item_id] = node
            for child in node.children:
                self._insert_query_node(item_id, child)
        else:
            text = parse_object(node)
            item_id = self.query_tree.insert(
                parent,
                "end",
                text=text,
                tags=("condition",),
                # open=True,
            )

            self.query_nodes[item_id] = node

    def _insert_new_group(self):
        selection = self.query_tree.selection()

        if not selection:
            # Bisherige Root-Items speichern
            root_items = self.query_tree.get_children("")

            # Neue Gruppe erstellen
            parent_id = self.query_tree.insert(
                "",
                "end",
                text="Neue-Gruppe",
                tags=("group",),
                open=True,
            )
            node = QueryGroup(LogicalOperator.OR, [])
            self.query_nodes[parent_id] = node

            # Alle bisherigen Items verschieben
            for item_id in root_items:
                self.query_tree.move(item_id, parent_id, "end")

            # Selection setzen
            self.query_tree.selection_set(parent_id)

            # Fokus setzen
            self.query_tree.focus(parent_id)

            # Event künstlich auslösen
            self.query_tree.event_generate("<<TreeviewSelect>>")
        else:
            selected_item = selection[0]
            item_id = self.query_tree.insert(
                selected_item,
                "end",
                text="Neue-Gruppe",
                tags=("group",),
            )
            node = QueryGroup(LogicalOperator.OR, [])
            self.query_nodes[item_id] = node

            # Selection setzen
            self.query_tree.selection_set(item_id)

            # Fokus setzen
            self.query_tree.focus(item_id)

            # Event künstlich auslösen
            self.query_tree.event_generate("<<TreeviewSelect>>")

    def _insert_new_condition(self) -> None:
        if self._has_pending_draft():
            self.show_message(
                "Nur ein Draft kann gleichzeitig bearbeitet werden!"
                " Speicher den Draft um einen neuen zu erstellen."
            )
            return
        selection = self.query_tree.selection()
        selection_id = selection[0] if selection else None

        selected_node = (
            self.query_nodes.get(selection_id) if selection_id else None
        )

        created_group = False
        moved_items = []
        parent_id: str = ""

        root_items = self.query_tree.get_children("")

        if not root_items:
            # Treeview ist leer: Condition direkt als Root-Item erstellen
            selection_id = ""

        elif not isinstance(selected_node, QueryGroup):
            if selection_id:
                parent_id = self.query_tree.parent(selection_id)
                moved_items = [selection_id]
            else:
                moved_items = list(root_items)

            # Neue OR-Gruppe erstellen
            selection_id = self.query_tree.insert(
                parent_id,
                "end",
                text="OR-Gruppe",
                tags=("group",),
                open=True,
            )

            self.query_nodes[selection_id] = QueryGroup(
                LogicalOperator.OR,
                [],
            )
            created_group = True

            # Bisherige Items verschieben
            for item_id in moved_items:
                self.query_tree.move(item_id, selection_id, "end")

        item_id = self.query_tree.insert(
            selection_id,  # type: ignore
            "end",
            text="Neue-Bedingung",
            tags=("condition",),
        )

        self.query_nodes[item_id] = QueryDraft()

        # Rollback-Informationen speichern
        self.pending_draft = {
            "item_id": item_id,
            "created_group": created_group,
            "group_id": selection_id if created_group else None,
            "original_parent": parent_id,
            "moved_items": moved_items,
        }

        self.query_tree.selection_set(item_id)
        self.query_tree.focus(item_id)
        self.query_tree.event_generate("<<TreeviewSelect>>")

    def _on_query_selection(self, event) -> None:
        selection = self.query_tree.selection()
        if not selection:
            self._clear_query_frame()
            return
        selected_item = selection[0]
        self.selected_node = self.query_nodes[selected_item]
        if isinstance(self.selected_node, QueryGroup):
            self._build_query_group_frame(self.selected_node.operator)
        elif isinstance(
            self.selected_node, (QueryCondition, QueryDatePartCondition)
        ):
            self._build_query_condition_frame(
                self.selected_node.field,
                self.selected_node.operator,
                self.selected_node.value,
            )
        elif isinstance(self.selected_node, (QueryDateRangeCondition)):
            self._build_query_condition_frame(
                self.selected_node.field,
                self.selected_node.operator,
                self.selected_node.start,
                self.selected_node.end,
            )
        elif isinstance(self.selected_node, (QueryDraft)):
            self._build_query_condition_frame(
                self.selected_node.field,
                self.selected_node.operator,
                self.selected_node.value,
                self.selected_node.end,
            )

    def _has_pending_draft(self) -> bool:
        """Checks whether an unfinished query draft exists."""

        return any(
            isinstance(node, QueryDraft) for node in self.query_nodes.values()
        )

    def _rollback_draft(self) -> None:
        # AI: gesamte Funktion
        if self.pending_draft is None:
            return

        draft = self.pending_draft

        # Draft entfernen
        self.query_tree.delete(draft["item_id"])
        self.query_nodes.pop(draft["item_id"], None)

        if draft["created_group"]:
            group_id = draft["group_id"]

            # Ursprüngliche Items zurückverschieben
            for item_id in draft["moved_items"]:
                self.query_tree.move(
                    item_id,
                    draft["original_parent"],
                    "end",
                )

            # Leere Gruppe entfernen
            self.query_tree.delete(group_id)
            self.query_nodes.pop(group_id, None)

        self.pending_draft = None
        self._refresh_query_tree()

    def _build_query_from_tree(self, item_id: str) -> Query:
        """Reconstructs a query from a Treeview item."""
        # AI: gesamte Funktion

        node = self.query_nodes[item_id]

        if isinstance(node, QueryDraft):
            try:
                return parse_draft(node)

            except ValueError as error:
                logger.error("Ungültige Bedingung: %s", error)
                raise

        if not isinstance(node, QueryGroup):
            return node

        children = [
            self._build_query_from_tree(child_id)
            for child_id in self.query_tree.get_children(item_id)
        ]

        return QueryGroup(
            operator=node.operator,
            children=children,
        )

    def _get_query_from_tree(self) -> Query:
        """Returns the complete query represented by the Treeview."""
        # AI: gesamte Funktion

        root_items = self.query_tree.get_children("")

        if len(root_items) == 1:
            return self._build_query_from_tree(root_items[0])

        return QueryGroup(
            operator=LogicalOperator.AND,
            children=[
                self._build_query_from_tree(item_id) for item_id in root_items
            ],
        )

    def _delete_selected_node(self) -> None:
        """Deletes the selected node and all its children."""
        # AI: gesamte Funkion

        selection = self.query_tree.selection()

        if not selection:
            return

        item_id = selection[0]

        def remove_from_query_nodes(node_id: str) -> None:
            """Removes a node and its descendants from query_nodes."""

            for child_id in self.query_tree.get_children(node_id):
                remove_from_query_nodes(child_id)

            self.query_nodes.pop(node_id, None)

        remove_from_query_nodes(item_id)

        # Item inklusive aller Children löschen
        self.query_tree.delete(item_id)

        # Auswahl und Bearbeitungsbereich zurücksetzen
        self.selected_node = None
        self._clear_query_frame()

        # Query aktualisieren
        query = (
            self._get_query_from_tree()
            if self.query_tree.get_children("")
            else None
        )
        if query:
            self.query = query
            self.rule = parse_object(self.query)
        else:
            self.show_message("Es können nicht alle Nodes gelöscht werden!")

        self._set_entry(entry=self.query_entry, value=self.rule)

        self.rule_in_entries.query = self.query
        self.rule_in_entries.rule_expression = self.rule
        self._refresh_query_tree()

    # --------------------------------------------------------------------- UI

    def init_ui(self) -> None:
        """Erstellt die Regel-Auswahl, Vorschau, Details und Aktionsleiste."""
        self._build_rule_selector()
        self._build_transaction_sheet()
        self._build_rule_details()
        self._build_query_details()
        self._build_footer()

        self.main_frame.columnconfigure(0, weight=1)
        self.main_frame.rowconfigure(2, weight=1)

    def _build_rule_selector(self) -> None:
        """Erstellt die Auswahl der vorhandenen Regeln."""
        frame = ttk.Frame(self.main_frame, padding=10)
        frame.grid(row=0, column=0, sticky="ew")

        ttk.Label(frame, text="Ausgewählte Zuordnungsregel:").grid(
            row=0, column=0, sticky="w"
        )

        values = ["Neue Regel erstellen"]
        index = 0
        if self.editing_mode:
            values = self.rule_names
            index = self.selected_rule_index

        self.rule_selector = ttk.Combobox(
            frame, state="readonly", values=values
        )
        self.rule_selector.grid(row=0, column=1, sticky="ew", padx=10)
        self.rule_selector.current(index)
        if self.editing_mode:
            self.rule_selector.bind(
                "<<ComboboxSelected>>", self._on_rule_selected
            )

        frame.columnconfigure(1, weight=1)

        # ============= Separator =============
        ttk.Separator(self.main_frame, orient="horizontal").grid(
            row=1, column=0, sticky="ew", padx=10
        )

    def _on_rule_selected(self, _event: tk.Event) -> None:
        """Combobox-Adapter für den Regelauswahl-Callback."""
        self._refresh_selection(overwrite=True)

    def _build_transaction_sheet(self) -> None:
        """Erstellt die nicht editierbare Transaktionsvorschau."""
        frame = ttk.Frame(self.main_frame, padding=10)
        frame.grid(row=2, column=0, sticky="nsew")

        self.sheet = tksheet.Sheet(
            frame, headers=self.sheet_header, data=self.sheet_data
        )
        self.sheet.set_all_column_widths()
        if self.sheet_data and len(self.sheet_data[0]) > 5:
            self.sheet.column_width(column=5, width=500)
        self.sheet.readonly(True)
        self.sheet.pack(fill="both", expand=True)

        # ============= Separator =============
        ttk.Separator(self.main_frame, orient="horizontal").grid(
            row=3, column=0, sticky="ew", padx=10
        )

    def _build_rule_details(self) -> None:
        """Erstellt Eingaben für Name, Priorität, Status,
        Kategorie und Query."""
        frame = ttk.Frame(self.main_frame, padding=10)
        frame.grid(row=4, column=0, sticky="ew")
        self.rule_detail_frame = frame

        # ====== Rule Name ======
        self._add_detail_label(frame, "Name der Zuordnungsregel:", 0)
        self.rule_name_entry = ttk.Entry(frame)
        self.rule_name_entry.grid(row=0, column=1, sticky="ew")
        self.rule_id_entry = ttk.Entry(frame, state="readonly")
        self.rule_id_entry.grid(row=0, column=2, sticky="ew", padx=10)

        # ====== Rule Priority ======
        self._add_detail_label(frame, "Priorität der Zuordnungsregel:", 1)
        self.priority_entry = ttk.Entry(frame)
        self.priority_entry.grid(row=1, column=1, sticky="ew", pady=5)

        # ====== Rule Enabled ======
        self._add_detail_label(frame, "Status der Zuordnungsregel:", 2)
        ttk.Checkbutton(
            frame, text="Zuordnung ist aktiviert", variable=self.enabled
        ).grid(row=2, column=1, sticky="w", padx=10)

        # ====== Rule Category ======
        self._add_detail_label(frame, "Kategorie der Zuordnungsregel:", 3)
        self.category_selector = ttk.Combobox(
            frame, values=self.category_names
        )
        self.category_selector.grid(row=3, column=1, sticky="ew", pady=5)
        self.category_selector.bind(
            "<<ComboboxSelected>>", self._category_selected
        )
        self.category_selector.bind("<KeyRelease>", self._filter_categories)
        self.category_id_entry = ttk.Entry(frame, state="readonly")
        self.category_id_entry.grid(row=3, column=2, sticky="ew", padx=10)

        # ====== Rule Query ======
        self._add_detail_label(frame, "Query der Zuordnungsregel:", 4)
        self.query_entry = ttk.Entry(frame)
        self.query_entry.grid(row=4, column=1, sticky="ew")
        self.show_query_details_button = ttk.Button(
            frame,
            text="Query übernehmen",
            width=20,
            padding=(0, 0),
            command=self.evaluate_manual_query,
        )
        # self.show_query_details_button.config(state="disabled")
        self.show_query_details_button.grid(row=4, column=2, padx=10)

        frame.columnconfigure(0, minsize=200)
        frame.columnconfigure(1, minsize=300, weight=1)
        self._refresh_selection(reload=False, overwrite=False)

        # ============= Separator =============
        ttk.Separator(self.main_frame, orient="horizontal").grid(
            row=5, column=0, sticky="ew", padx=10
        )

    def _build_query_details(self) -> None:
        frame = ttk.Frame(self.main_frame, padding=10)
        frame.grid(row=6, column=0, sticky="ew")
        frame.columnconfigure(0, weight=1)
        self.query_detail_frame = frame

        # ============= Query Editor =============
        query_frame = ttk.LabelFrame(
            frame, text="Query bearbeiten", padding=10
        )
        query_frame.grid(row=0, column=0, sticky="nsew")

        query_frame.columnconfigure(0, weight=3)
        query_frame.columnconfigure(1, weight=2)
        query_frame.rowconfigure(0, weight=1)

        # ====== Query Tree ======
        tree_frame = ttk.Frame(query_frame)
        tree_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 10))

        tree_frame.columnconfigure(0, weight=1)
        tree_frame.rowconfigure(0, weight=1)

        self.query_tree = ttk.Treeview(
            tree_frame,
            columns=(),
            show="tree headings",
            selectmode="browse",
        )

        self.query_tree.heading("#0", text="Element")
        # self.query_tree.heading("value", text="Bedingung")

        self.query_tree.column("#0", width=700, minwidth=120)
        # self.query_tree.column("value", width=100, minwidth=100)

        self.query_tree.grid(row=0, column=0, sticky="nsew")

        tree_scrollbar = ttk.Scrollbar(
            tree_frame, orient="vertical", command=self.query_tree.yview
        )
        tree_scrollbar.grid(row=0, column=1, sticky="ns")

        self.query_tree.configure(yscrollcommand=tree_scrollbar.set)

        # ====== Query Tree Tags ======
        self.query_tree.tag_configure("group", foreground="#D69E36")
        self.query_tree.tag_configure("condition", foreground="#3989D6")

        # ====== Query Actions ======

        action_frame = ttk.Frame(tree_frame)
        action_frame.grid(
            row=1, column=0, columnspan=2, sticky="ew", pady=(10, 0)
        )

        ttk.Button(
            action_frame,
            text="Gruppe hinzufügen",
            command=self._insert_new_group,
        ).pack(side="left", padx=(0, 5))

        ttk.Button(
            action_frame,
            text="Bedingung hinzufügen",
            command=self._insert_new_condition,
        ).pack(side="left", padx=5)

        ttk.Button(
            action_frame, text="Löschen", command=self._delete_selected_node
        ).pack(side="right")

        # ====== Query Element Editor ======
        editor_frame = ttk.LabelFrame(
            query_frame, text="Element bearbeiten", padding=10
        )
        editor_frame.grid(row=0, column=1, sticky="nsew")

        editor_frame.columnconfigure(1, weight=1)
        self.editor_frame = editor_frame

        # ====== Query Selection ======
        self.query_tree.bind("<<TreeviewSelect>>", self._on_query_selection)

        self._refresh_query_tree()

        # ====== Frame Configuration ======
        query_frame.columnconfigure(0, weight=1)
        query_frame.rowconfigure(0, weight=1)

        # ============= Separator =============
        ttk.Separator(self.main_frame, orient="horizontal").grid(
            row=7, column=0, sticky="ew", padx=10
        )

    def _clear_query_frame(self) -> None:
        frame = self.editor_frame
        for widget in frame.winfo_children():
            widget.destroy()

    def _build_query_group_frame(self, operator: str):
        frame = self.editor_frame
        for widget in frame.winfo_children():
            widget.destroy()

        ttk.Label(frame, text="Operator:").grid(
            row=0, column=0, sticky="w", pady=5
        )

        self.operator_selector = ttk.Combobox(
            frame, values=("AND", "OR"), state="readonly"
        )
        self.operator_selector.current(0)
        if operator == "OR":
            self.operator_selector.current(1)
        self.operator_selector.grid(
            row=0, column=1, sticky="ew", padx=(10, 0), pady=5
        )

        # ====== Speichern ======
        ttk.Button(
            frame, text="Übernehmen", command=self.change_group_node_operator
        ).grid(row=1, column=0, columnspan=2, sticky="ew")

    def change_group_node_operator(self) -> None:
        if isinstance(self.selected_node, QueryGroup):
            new_operator = LogicalOperator(self.operator_selector.get())
            self.selected_node.operator = new_operator
        try:
            self.query = self._get_query_from_tree()
        except ValueError:
            self._rollback_draft()
            self.query = self._get_query_from_tree()
        self.rule = parse_object(self.query)
        self._set_entry(entry=self.query_entry, value=self.rule)
        self.rule_in_entries.query = self.query
        self.rule_in_entries.rule_expression = self.rule
        self._refresh_query_tree()

    def _build_query_condition_frame(
        self,
        field: str | None = None,
        operator: str | None = None,
        value: QueryValue = None,
        end: str | None = None,
    ):
        frame = self.editor_frame
        for widget in frame.winfo_children():
            widget.destroy()

        # ====== Field ======
        ttk.Label(frame, text="Feld:").grid(
            row=0, column=0, sticky="w", pady=5
        )

        fields = [x.field for x in QUERY_FIELDS.values()]
        self.field_selector = ttk.Combobox(
            frame, values=fields, state="readonly"
        )
        if field:
            current = fields.index(field)
            self.field_selector.current(current)
        self.field_selector.grid(
            row=0, column=1, sticky="ew", padx=(10, 0), pady=5
        )
        self.field_selector.bind("<<ComboboxSelected>>", self._field_selected)

        if field is not None:
            # ====== Operator ======
            ttk.Label(frame, text="Operator:").grid(
                row=1, column=0, sticky="w", pady=5
            )

            datentyp = QUERY_FIELDS[field].field_type
            operators = FIELD_OPERATORS[datentyp]
            self.operator_selector = ttk.Combobox(
                frame, values=operators, state="readonly"
            )
            if operator:
                current = operators.index(operator)
                self.operator_selector.current(current)
            self.operator_selector.grid(
                row=1, column=1, sticky="ew", padx=(10, 0), pady=5
            )
            self.operator_selector.bind(
                "<<ComboboxSelected>>", self._operator_selected
            )

            # ====== Value ======
            value_label = ttk.Label(frame, text="Wert")
            value_label.grid(row=2, column=0, sticky="w", pady=5)
            if QUERY_FIELDS[field].field_type == QueryFieldType.BOOLEAN:
                values = ["True", "False"]
                self.value_selector = ttk.Combobox(
                    frame, values=["True", "False"], state="readonly"
                )
                if isinstance(value, str):
                    current = values.index(value)
                    self.value_selector.current(current)
                self.operator_selector.grid(
                    row=2, column=1, sticky="ew", padx=(10, 0), pady=5
                )
            elif operator and (
                operator == DatePartOperator.WEEKDAY
                or operator == DatePartOperator.MONTH
            ):
                if operator == DatePartOperator.WEEKDAY:
                    values = [
                        "Montag",
                        "Dienstag",
                        "Mittwoch",
                        "Donnerstag",
                        "Freitag",
                        "Samstag",
                        "Sonntag",
                    ]
                else:  # operator == DatePartOperator.MONTH:
                    values = [
                        "Januar",
                        "Februar",
                        "März",
                        "April",
                        "Mai",
                        "Juni",
                        "Juli",
                        "August",
                        "September",
                        "Oktober",
                        "November",
                        "Dezember",
                    ]

                self.value_selector = ttk.Combobox(
                    frame, values=values, state="readonly"
                )
                if isinstance(value, int):
                    index = (
                        value
                        if operator == DatePartOperator.WEEKDAY
                        else value - 1
                    )

                    value = values[index]
                    current = values.index(value)
                    self.value_selector.current(current)
                self.value_selector.grid(
                    row=2, column=1, sticky="ew", padx=(10, 0), pady=5
                )
            elif operator and (
                operator == DateRangeOperator.BETWEEN
                or operator == DateRangeOperator.DATE_RANGE
            ):
                value_label.config(text="Vom:")
                self.start_selector = ttk.Entry(frame)
                if value:
                    self._set_entry(
                        entry=self.start_selector, value=str(value)
                    )
                self.start_selector.grid(
                    row=2, column=1, sticky="ew", padx=(10, 0), pady=5
                )
                ttk.Label(frame, text="bis zum:").grid(
                    row=3, column=0, sticky="w", pady=5
                )
                self.end_selector = ttk.Entry(frame)
                if value:
                    self._set_entry(entry=self.end_selector, value=str(end))
                self.end_selector.grid(
                    row=3, column=1, sticky="ew", padx=(10, 0), pady=5
                )
            else:
                self.value_selector = ttk.Entry(frame)
                if value:
                    self._set_entry(
                        entry=self.value_selector, value=str(value)
                    )
                self.value_selector.grid(
                    row=2, column=1, sticky="ew", padx=(10, 0), pady=5
                )

            # ====== Speichern ======
            ttk.Button(
                frame,
                text="Übernehmen",
                command=self.change_condition_node_operator,
            ).grid(row=4, column=0, columnspan=2, sticky="ew")

    def change_condition_node_operator(self) -> None:
        if not isinstance(
            self.selected_node,
            (QueryCondition, QueryDraft),
        ):
            return

        new_field = self.field_selector.get()
        operator_value = self.operator_selector.get()
        new_value = self.value_selector.get()

        # Operator bestimmen
        if isinstance(self.selected_node, QueryDraft):
            operator_types = (
                QueryOperator,
                DatePartOperator,
                DateRangeOperator,
            )

            new_operator = next(
                (
                    operator_type(operator_value)
                    for operator_type in operator_types
                    if operator_value in operator_type._value2member_map_
                ),
                None,
            )

            if new_operator is None:
                raise ValueError(f"Unknown operator: {operator_value}")

            self.selected_node.field = new_field
            self.selected_node.operator = new_operator
            self.selected_node.value = new_value

        else:
            new_operator = QueryOperator(operator_value)

            self.selected_node.field = new_field
            self.selected_node.operator = new_operator
            self.selected_node.value = new_value

        try:
            self.query = self._get_query_from_tree()

        except ValueError:
            self._rollback_draft()
            self.query = self._get_query_from_tree()

        self.rule = parse_object(self.query)

        self._set_entry(entry=self.query_entry, value=str(self.rule))

        self.rule_in_entries.query = self.query
        self.rule_in_entries.rule_expression = self.rule

        self._refresh_query_tree()

    def _field_selected(self, event):
        field = self.field_selector.get()
        self._build_query_condition_frame(field=field)

    def _operator_selected(self, event):
        field = self.field_selector.get()
        operator = self.operator_selector.get()
        self._build_query_condition_frame(field=field, operator=operator)

    @staticmethod
    def _add_detail_label(frame: ttk.Frame, text: str, row: int) -> None:
        """Fügt ein einheitlich ausgerichtetes Beschriftungsfeld hinzu."""
        ttk.Label(frame, text=text).grid(row=row, column=0, sticky="ew")

    def _build_footer(self) -> None:
        """Erstellt Test-, Speichern- und Abbrechen-Schaltflächen."""
        frame = ttk.Frame(self.main_frame, padding=10)
        frame.grid(row=8, column=0, sticky="ew")

        ttk.Button(
            frame, text="Testen", width=30, command=self.test_rule
        ).grid(row=0, column=0, padx=10)
        ttk.Button(
            frame, text="Speichern", width=30, command=self.save_rule
        ).grid(row=0, column=1, padx=10)
        ttk.Button(
            frame, text="Abbrechen", width=30, command=self.destroy
        ).grid(row=0, column=2, padx=10)

    # --------------------------------------------------------------- actions

    def evaluate_manual_query(self) -> None:
        manual_query: str = self.query_entry.get()
        manual_query_object = None
        try:
            manual_query_object = parse_string(manual_query)
        except ValueError as e:
            logger.warning("Manual query string is invalid")
            logger.info(e)

        if manual_query_object:
            self._get_rule_from_entries()
            self._refresh_selection(reload=False)
            self._refresh_query_tree()

    def save_rule(self) -> None:
        """Speichert eine Regel."""
        self._get_rule_from_entries()
        if self.editing_mode:
            edit_category_rule(self.rule_in_entries)
        else:
            print(self.rule_in_entries)
            add_category_rule(self.rule_in_entries)
        # self._load_rules()
        self.destroy()
        # TODO: add better save handling (destroy)

    def test_rule(self) -> None:
        """Wendet die aktuell ausgewählte Regel auf alle Transaktionen an."""
        self._get_rule_from_entries()
        rule = self.rule_in_entries
        matching_transactions: list[TransactionImportView] = []

        for transaction in self.transactions_by_view_id.values():
            # Vorherige Testergebnisse entfernen, damit ein erneuter Test keine
            # veralteten Kategoriezuweisungen in der Tabelle stehen lässt.
            transaction.category_id = 0
            if not rule.enabled or not evaluate(rule, transaction):
                continue

            transaction.category_id = rule.category_id
            matching_transactions.append(transaction)

        self.sheet_data = format_data(
            matching_transactions, TRANSACTION_TABLE_COLUMNS
        )
        self.reload()
