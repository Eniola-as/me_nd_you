from django.conf import settings


def email_delivery(request):
    return {"email_enabled": settings.EMAIL_ENABLED}


def database_reset_notice(request):
    return {"database_reset_notice": settings.DATABASE_RESET_NOTICE}
