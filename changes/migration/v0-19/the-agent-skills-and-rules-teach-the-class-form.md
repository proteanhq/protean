---
table: cli
order: 180
---
**The agent skills and rules teach the class form**

Files that `protean dx install` or `protean new` 0.18 wrote still teach the domain decorators, and the 0.18 Claude Code plugin teaches the old field functions too.
In code written from these files, an element decorator raises `AttributeError`, and an import of the `Base*` name of an element kind raises `ImportError`.
See [The element decorators are removed](#the-element-decorators-are-removed).
Each skill's example file `assets/<stem>.py` is now a folder `assets/<stem>/`.
The `generate-test-scaffold` skill has a `tests/conftest.py` in each example folder, which imports the domain from `myapp.domain`, in place of the shared `assets/conftest.py`.

---fix---

Run [`protean dx refresh`](../../reference/cli/project/dx.md#verbs).
Claude Code plugin users run `claude plugin marketplace update proteanhq`, then `claude plugin update protean@proteanhq`.
Change prompts and scripts that name `assets/<stem>.py`.
