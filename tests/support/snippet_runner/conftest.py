"""Keep the main suite from collecting these files.

``tests/support/snippets.py`` copies ``snippet_child.py`` into a scratch folder
and runs it there as a script in a child interpreter. Importing it would read a
job file from ``sys.argv``.
"""

collect_ignore_glob = ["*.py"]
