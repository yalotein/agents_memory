# sql

The database setup for the demo agent fleet. `deploy/docker-compose.test.yml` mounts this folder
into the test Postgres container, which runs the script on first start.

| File | What it does |
| --- | --- |
| [init.sql](init.sql) | Creates the demo tables, such as agent messages and the A2A call log |
