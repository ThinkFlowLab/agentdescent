Fixed
Bare `plan` on a starter spec whose `model` / `default_base_url` are still
placeholders now says `next: re-run init / algorithms run with --model /
--base-url ...`, naming both starter writers as the error text does. It used
to name only `algorithms run`, a verb with a required algorithm `name` that a
user who wrote the spec with `init` (the Path A recipe) never ran. When the
cases file also has fewer than 4 rows, the `next` now names the cases-file
repair first, as `algorithms run` already does. `algorithms run`'s own `next`
is unchanged (#1423).
