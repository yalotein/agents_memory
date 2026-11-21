# fixtures

Sample env files used by the secret scanner's tests. Neither file holds a real secret.

| File | What it is |
| --- | --- |
| [fresh.env](fresh.env) | Placeholder values only. The scanner must pass it. |
| [insecure.env](insecure.env) | Known insecure defaults on purpose. The scanner must flag it. Never use these values anywhere real. |
