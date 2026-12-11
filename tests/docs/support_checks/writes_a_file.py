from pathlib import Path


def test_write():
    Path("docs_example_output.txt").write_text("x")
    print("cwd=" + str(Path.cwd()))
