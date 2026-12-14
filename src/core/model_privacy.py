from core.app_settings import AppSettings


DISABLED_MESSAGE = '智能服务已关闭。请前往「设置 → 模型与数据」开启智能服务。'


def model_requests_enabled():
    return AppSettings.settings().value('privacy/model_requests', False, type=bool)
