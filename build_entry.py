"""Point d'entrée pour le build PyInstaller (version gelée).

Lance l'interface Partition Studio exactement comme `python -m app.studio`.
Ce fichier n'est utilisé que par la construction de l'exécutable Windows.
"""
from app.studio import main

if __name__ == "__main__":
    main()