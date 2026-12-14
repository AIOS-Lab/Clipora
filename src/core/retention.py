POLICIES = {
    'all': ('全部保留', {}),
    '7d': ('最近 7 天', {'days': 7}),
    '30d': ('最近 30 天', {'days': 30}),
    '90d': ('最近 90 天', {'days': 90}),
    '365d': ('最近 1 年（365 天）', {'days': 365}),
    '1000n': ('最近 1,000 条', {'limit': 1000}),
    '10000n': ('最近 10,000 条', {'limit': 10000}),
}


def current_policy(settings):
    key = settings.value('history/retention', 'all', type=str)
    return key if key in POLICIES else 'all'
