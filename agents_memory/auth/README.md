# auth

Access-key checks shared by the memory server, the platform and the A2A demo fleet. An
*access key* (an `sk_am_` key) is the bearer token a person or agent sends to prove who
they are.

| File | What it does |
| --- | --- |
| [apikey.py](apikey.py) | Creates and hashes keys (the sha256 hash is stored, never the secret; at most the key's shape beside it, first characters and last four), checks a presented key in constant time so timing leaks nothing, and maps it to a user and tenant. Also tracks whether a key is active or revoked. |
| [principal.py](principal.py) | Turns a checked key or a signed-in account into one *principal*: the user, and the personal or team workspace the request acts in |
| [__init__.py](__init__.py) | Exposes the two modules above |
