import json

from django.contrib.auth.mixins import LoginRequiredMixin
from django.db import transaction
from django.http import JsonResponse
from django.views.decorators.http import require_GET, require_POST
from django.views.generic import TemplateView

from .capture_form_configuration import metadata
from .capture_stations import criteria
from .custom_capture import apply_changes, load_grid
from .decorators import wx_mapped_permission_required
from .mixins import WxPermissionRequiredMixin
from .models import CaptureForm, Station


class CustomForms(WxPermissionRequiredMixin, LoginRequiredMixin, TemplateView):
    template_name = 'wx/data/custom_forms.html'

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['custom_options'] = dict(
            forms=[metadata(f) for f in CaptureForm.objects.filter(is_active=True, is_system=False).order_by('name')],
            stations={key:list(Station.objects.filter(**criteria(synoptic=key=='intraday'))
                               .order_by('name').values('id','name','code','utc_offset_minutes'))
                      for key in ('intraday','daily')})
        return ctx


@wx_mapped_permission_required
@require_POST
def remove(request):
    try:
        data = json.loads(request.body)
        with transaction.atomic():
            form = CaptureForm.objects.select_for_update().get(slug=data['slug'], is_system=False)
            if type(data['revision']) is not int or form.revision != data['revision']:
                raise ValueError
            form.delete()
        return JsonResponse({'success':True})
    except (ValueError, TypeError, KeyError, CaptureForm.DoesNotExist):
        return JsonResponse({'message':'Configuration changed or unavailable. Reload first.'},status=409)


@wx_mapped_permission_required
@require_GET
def load(request):
    try:
        return JsonResponse(load_grid(request.GET['slug'], int(request.GET['station']), request.GET['period']))
    except (ValueError, KeyError, OverflowError):
        return JsonResponse({'message':'Check the form, eligible station and reporting period. Reload if the form changed.'},status=400)


def _queue(request, deleting):
    from .tasks import save_custom_capture
    try:
        payload = json.loads(request.body)
        observer = f'{request.user.username} - {request.user.get_full_name()}'
        apply_changes(payload, observer, deleting, preview=True)
    except (ValueError, TypeError, KeyError, OverflowError) as exc:
        return JsonResponse({'message':str(exc) or 'Invalid submission.'},status=409)
    job = save_custom_capture.delay(payload, observer, deleting)
    return JsonResponse({'task':job.id},status=202)


@wx_mapped_permission_required
@require_POST
def save(request):
    return _queue(request, False)


@wx_mapped_permission_required
@require_POST
def delete(request):
    return _queue(request, True)
