import sys


def start() -> int:
    if len(sys.argv) == 3 and sys.argv[1] == "--wykonaj":     # krótki przebieg po zgodzie administratora: sam zapis plików
        from sppl.elevate import helper
        return helper(sys.argv[2])
    from sppl.app import main
    return main()


if __name__ == "__main__":
    sys.exit(start())
