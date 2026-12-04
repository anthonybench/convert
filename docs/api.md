# Library API

`sleepyconvert/api.py` exposes the conversion engine to other Python programs.

```python
from sleepyconvert.api import SUPPORTED_EXTENSIONS, canConvert, convertFile
```

| Name                   | Purpose                                                             |
| ---------------------- | ------------------------------------------------------------------- |
| `canConvert(a, b)`     | `True` when extensions `a` and `b` differ and share a category      |
| `convertFile(in, out)` | Convert, creating `out`'s parent dirs; returns the resolved `out`   |
| `SUPPORTED_EXTENSIONS` | Category name → tuple of extensions                                 |

`convertFile` raises `ValueError` for an unsupported pair and `FileNotFoundError`
for a missing input.

## Differences from the CLI

The CLI (`cli/command_logic.py`) also loads `~/sleepyconfig/params.yml` (creating
it when absent), configures logging, prints `Created …`, and copies outputs to the
archive directory. The API does none of that, so it is safe in containers and
services where the home directory may be read-only or meaningless.
