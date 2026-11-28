import tkinter as tk


def add_to_menu(window, menu_bar):
    help_menu = tk.Menu(menu_bar, tearoff=0)
    help_menu.add_command(
        label="Hilfe (WIP)",
        command=lambda: window.show_message("Feature in Arbeit."),
    )

    help_menu.add_separator()

    help_menu.add_command(label="Reload", command=lambda: window.reload())

    menu_bar.add_cascade(label="Hilfe", menu=help_menu)
