"""All cases of the suite: (id, group, function(checks))."""

from . import g_attacks


def cases(env):
    yield from g_attacks.cases(env)
