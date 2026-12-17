from django.conf import settings

from cornerwatch.buildinfo import get_build_info


def cornerwatch(request):
    return {
        "build": get_build_info(),
        "agency_name": settings.CORNERWATCH["AGENCY_NAME"],
    }
