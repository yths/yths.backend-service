# Issues

Open work only. An item is deleted when it is done; the commit that closes it says how, and
`git log -- docs/issues.md` keeps every entry that was ever here.

## Pacman Hook

- [ ] Parameterize the hardcoded UID range (`1000..59999`) in `_primary_user` for
  distributions that use different conventions
- [ ] `update_count` treats every distribution other than Ubuntu as Arch
    - (2026-11-15) on Fedora or Debian both Arch commands are missing, which now counts as 0
      rather than failing, so `updates` reads 0 there instead of the real count.
