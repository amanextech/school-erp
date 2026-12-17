# Workstream grant fragments

`provision-database.ps1` loads every `*.ps1` file in this directory (in name order) and merges
the table grants they declare into its own lists. A workstream that adds tables adds one file
here (for Student Foundation: `student.ps1`) instead of editing the shared lists in
`provision-database.ps1`, so the Acer and ASUS workstreams do not conflict in that file.

A fragment defines `$appWritesExtra` and/or `$authorityWritesExtra` in the same form as the
shared lists: `table_name = '<INSERT: * | column list | empty>', '<UPDATE: column list | empty>'`.

```powershell
$appWritesExtra = [ordered]@{
    some_new_table = '*', 'status, updated_at, row_version'
}
```

Rules: a table already granted in `provision-database.ps1` (or in another fragment) is refused;
a table that is not migrated yet only produces the usual "Not migrated yet" warning. Grants are
applied to disposable databases by `verify-environment.ps1` and to the persistent databases only
when the Product Owner approves running the provisioning script after a milestone activation.
Fragments must match `backend/tests/test_db_privileges.py` expectations for the tables they add.
