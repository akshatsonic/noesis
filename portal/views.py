import hashlib
import secrets

from django.conf import settings
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .forms import SignupForm, TenantForm
from .models import DestinationApproval, Membership, SourceRevision, Tenant


def index(request):
    return redirect('tenant_list' if request.user.is_authenticated else 'login')


def signup(request):
    if request.user.is_authenticated:
        return redirect('tenant_list')
    form = SignupForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        user = form.save()
        login(request, user)
        return redirect('tenant_list')
    return render(request, 'portal/form.html', {'form': form, 'title': 'Create admin account', 'action': 'Sign up'})


@login_required
def tenant_list(request):
    tenants = Tenant.objects.filter(membership__user=request.user).order_by('name')
    return render(request, 'portal/tenants.html', {'tenants': tenants})


def new_join_code(tenant):
    code = secrets.token_urlsafe(24)
    tenant.join_code_hash = hashlib.sha256(code.encode()).hexdigest()
    tenant.save(update_fields=['join_code_hash'])
    return code


@login_required
def tenant_create(request):
    form = TenantForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            tenant = form.save()
            Membership.objects.create(user=request.user, tenant=tenant)
            code = new_join_code(tenant)
        return render(request, 'portal/join_code.html', {'tenant': tenant, 'join_code': code})
    return render(request, 'portal/form.html', {'form': form, 'title': 'Create tenant', 'action': 'Create tenant'})


@login_required
def tenant_join(request):
    error = None
    if request.method == 'POST':
        slug = request.POST.get('slug', '').strip()
        code = request.POST.get('code', '').strip()
        tenant = Tenant.objects.filter(slug=slug).first()
        supplied_hash = hashlib.sha256(code.encode()).hexdigest()
        if tenant and tenant.join_code_hash and secrets.compare_digest(tenant.join_code_hash, supplied_hash):
            Membership.objects.get_or_create(user=request.user, tenant=tenant)
            return redirect('tenant_home', slug=tenant.slug)
        error = 'Tenant or join code is invalid.'
    return render(request, 'portal/join.html', {'error': error})


def member_tenant(request, slug):
    return get_object_or_404(Tenant, slug=slug, membership__user=request.user)


@login_required
def tenant_home(request, slug):
    tenant = member_tenant(request, slug)
    approvals = set(DestinationApproval.objects.filter(tenant=tenant).values_list('kind', 'url'))
    destinations = [
        {'kind': kind, 'label': label, 'url': url, 'approved': (kind, url) in approvals}
        for kind, (label, url) in settings.NOESIS_PROCESSING_DESTINATIONS.items()
    ]
    return render(request, 'portal/home.html', {
        'tenant': tenant, 'destinations': destinations,
        'approved_count': sum(item['approved'] for item in destinations),
        'content_count': SourceRevision.objects.filter(tenant=tenant).count(),
    })


@login_required
@require_POST
def approve_destination(request, slug, kind):
    tenant = member_tenant(request, slug)
    destination = settings.NOESIS_PROCESSING_DESTINATIONS.get(kind)
    if destination is None:
        raise Http404
    if request.POST.get('url') != destination[1]:
        return HttpResponse('Destination changed. Reload the tenant page and review the current URL.', status=409)
    DestinationApproval.objects.get_or_create(
        tenant=tenant, kind=kind, url=destination[1], defaults={'approved_by': request.user}
    )
    return redirect('tenant_home', slug=slug)


@login_required
@require_POST
def revoke_destination(request, slug, kind):
    tenant = member_tenant(request, slug)
    destination = settings.NOESIS_PROCESSING_DESTINATIONS.get(kind)
    if destination is None:
        raise Http404
    DestinationApproval.objects.filter(tenant=tenant, kind=kind, url=destination[1]).delete()
    return redirect('tenant_home', slug=slug)


@login_required
@require_POST
def rotate_join_code(request, slug):
    tenant = member_tenant(request, slug)
    code = new_join_code(tenant)
    return render(request, 'portal/join_code.html', {'tenant': tenant, 'join_code': code})


@login_required
def source_list(request, slug):
    tenant = member_tenant(request, slug)
    items = SourceRevision.objects.filter(tenant=tenant).order_by('title')
    return render(request, 'portal/content.html', {'tenant': tenant, 'items': items})


@login_required
def source_revision(request, slug, item_id):
    tenant = member_tenant(request, slug)
    item = get_object_or_404(SourceRevision, tenant=tenant, pk=item_id)
    return render(request, 'portal/item.html', {'tenant': tenant, 'item': item})
