"""Questions posées dans le terminal : texte libre, choix unique, choix de langues."""

from __future__ import annotations


def ask(prompt: str) -> str:
    try:
        return input(prompt).strip()
    except EOFError:
        raise SystemExit("\nEntrée interrompue.")


def choose(prompt: str, options: list[str], default: str | None = None) -> str:
    print(f"\n{prompt}")
    for i, item in enumerate(options, 1):
        print(f"  {i}. {item}" + (" (défaut)" if item == default else ""))
    while True:
        value = ask("Choix : ")
        if not value and default is not None:
            return default
        if value.isdigit() and 1 <= int(value) <= len(options):
            return options[int(value) - 1]
        print("Choix invalide.")


def languages(prompt: str, available: list[str], default: list[str] | None = None) -> list[str]:
    """Choix de langues. Entrée : `default` (la sélection préparée par l'analyse), sinon aucune."""
    if not available:
        print(f"\n{prompt} : aucune langue disponible.")
        return []
    default = [lang for lang in (default or []) if lang in available]
    print(f"\n{prompt}")
    for i, lang in enumerate(available, 1):
        print(f"  {i}. {lang}" + (" (défaut)" if lang in default else ""))
    print("  A. Toutes\n  N. Aucune")
    while True:
        value = ask("Sélection (ex. 1,2 / A / N) : ").lower()
        if value == "a":
            return available[:]
        if value == "":
            return default[:]
        if value == "n":
            return []
        try:
            indexes = sorted({int(x.strip()) for x in value.split(",")})
            if indexes and all(1 <= x <= len(available) for x in indexes):
                return [available[x - 1] for x in indexes]
        except ValueError:
            pass
        print("Sélection invalide.")
