# Say in a pull request what it breaks

One comment names the columns that go, what still reads them and the dashboards behind. Later pushes update it. Without a known break there is none.

1. Copy [this workflow](../.github/workflows/breaks.yml). Change the paths, install your dbt adapter, and use
   `Paradiddle131/PipeOPS/breaks@main`.
2. dbt compiles the project before and after the change, so it needs a warehouse. An empty one will do, such as a
   `postgres` service in the job, unless your models ask it for data. `compile:` takes another command.
3. `config:` is your `pipeops.yml`, for readers that dbt doesn't know. It counts once it is on the base branch.

## What it leaves out

In a public repository the comment speaks only of `public` tables, elsewhere up to `internal`. `audience:` changes
that. A confidential table can be named as a possible reader, never what it reads. Of secret tables it says nothing, so
silence is no promise. Unlabelled tables count as confidential, unless `unlabelled` says otherwise.

Pull requests from forks get no comment, as GitHub lets their workflows write nothing. The run's summary has it.
