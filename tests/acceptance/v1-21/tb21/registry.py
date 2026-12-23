"""All cases of the suite: (id, group, function(checks))."""

from . import g_attacks, g_contract, g_fixtures, g_imageuser, g_journeys, g_lineend, g_regressions, g_scenarios


def cases(env):
    yield from g_attacks.cases(env)
    yield from g_scenarios.cases(env)
    yield from g_journeys.cases(env)
    yield from g_contract.cases(env)
    yield from g_fixtures.cases(env)
    yield from g_regressions.cases(env)
    yield from g_imageuser.cases(env)
    yield from g_lineend.cases(env)
