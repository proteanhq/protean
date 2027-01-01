# An import that does not resolve

```python
import missing_thing  # expect: mypy=import-not-found pyright=reportMissingImports

print(missing_thing)
```
