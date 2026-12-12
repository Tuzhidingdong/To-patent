from to_patent import main


def test_cli_routes_all_modes(capsys):
    for mode in ("draft", "revise", "audit", "submit"):
        assert main(["--mode", mode]) == 0
    output = capsys.readouterr().out
    assert "[draft]" in output
    assert "[submit]" in output
