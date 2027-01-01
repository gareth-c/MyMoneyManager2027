# Contributing

You are welcome to use and change MyMoneyManager. If you improve it, please send the change back
as a pull request, so everyone gets it. If you publish your own version, please keep a link to
this project.

These two are requests. What you must do is set out in [LICENSE](LICENSE): among other things, if
you distribute a changed version, or let others use it over a network, you must offer them its
source under the same licence.

## Before you open a pull request

- `python -m pylint mymoney/ web/` scores 10.00/10 and `python -m pytest` passes.
- Add a `CHANGELOG.md` entry for anything a user would notice.
- Never include real financial data, names, account numbers, keys or anything from `data/` or
  `config/config.yaml`. Use made-up examples.

By sending a change you agree that it is licensed under the AGPL-3.0, like the rest of the project.
