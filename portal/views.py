import hashlib
import secrets

from django.conf import settings
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST
from neo4j.exceptions import ServiceUnavailable

from .forms import OntologyForm, SignupForm, TenantForm
from .models import ConnectorInstallation, DestinationApproval, Membership, OntologyVersion, SourceRevision, Tenant, UploadedDocument
from .ontology import OntologyError, TEMPLATE, describe, describe_graph, parse_ontology
from .ingestion import EXAMPLE_CONTENT, example_item, ingest
from .graph import GraphStore
from .connectors.api import ConnectorError, registry
from .connectors.sync import install_source, sync_source, validate_tenant_credentials
import json
import logging


logger = logging.getLogger(__name__)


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
    return render(request, 'portal/form.html', {'form': form, 'title': 'Create account', 'action': 'Sign up'})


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
    sources = SourceRevision.objects.filter(tenant=tenant, deleted=False)
    return render(request, 'portal/home.html', {
        'tenant': tenant, 'destinations': destinations,
        'approved_count': sum(item['approved'] for item in destinations),
        'content_count': sources.count(),
        'recent_sources': sources.order_by('-pk')[:4],
        'ontology': OntologyVersion.objects.filter(tenant=tenant, active=True).first(),
        'connector_count': ConnectorInstallation.objects.filter(tenant=tenant).count(),
        'document_count': UploadedDocument.objects.filter(tenant=tenant, status='ready').count(),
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
    items = SourceRevision.objects.filter(tenant=tenant, deleted=False).order_by('title')
    predicate = request.GET.get('predicate')
    context = {'tenant': tenant, 'items': items}
    if predicate:
        context['property_name'] = request.GET.get('property') or predicate
        try:
            claims = GraphStore().graph_search(tenant, predicate)
        except ServiceUnavailable:
            context['graph_unavailable'] = True
        else:
            sources = {
                (item.source_id, item.revision): item
                for item in items.filter(source_id__in={claim.source_revision.source_id for claim in claims})
            }
            context['evidence'] = [
                {'item': item, 'line': claim.evidence.line_number, 'text': claim.evidence.text}
                for claim in claims
                if (item := sources.get((claim.source_revision.source_id, claim.source_revision.revision)))
            ]
    return render(request, 'portal/content.html', context)


@login_required
def source_original(request, slug, item_id):
    tenant = member_tenant(request, slug)
    item = get_object_or_404(SourceRevision, tenant=tenant, pk=item_id, deleted=False)
    return render(request, 'portal/source_original.html', {'tenant': tenant, 'item': item,
        'lines': list(enumerate(item.content.splitlines(), 1))})


@login_required
def source_revision(request, slug, item_id):
    tenant = member_tenant(request, slug)
    item = get_object_or_404(SourceRevision, tenant=tenant, pk=item_id, deleted=False)
    context = {'tenant': tenant, 'item': item}
    store = GraphStore()
    try:
        claims = store.claims_for_revision(tenant, item.source_id, item.revision)
        unmapped = store.unmapped_for_revision(tenant, item.source_id, item.revision)
    except ServiceUnavailable:
        logger.warning('Memgraph is unavailable while loading source revision %s', item.pk)
        context['graph_unavailable'] = True
    else:
        context.update(claims=claims, unmapped=unmapped)
    return render(request, 'portal/item.html', context)


@login_required
def ontology(request, slug):
    tenant = member_tenant(request, slug)
    active = OntologyVersion.objects.filter(tenant=tenant, active=True).first()
    form = OntologyForm(request.POST or None, request.FILES or None)
    if request.method == 'POST' and form.is_valid():
        mode = form.cleaned_data['mode']
        try:
            if mode == 'template':
                graph = parse_ontology(TEMPLATE)
            elif mode == 'extend':
                if active is None:
                    raise OntologyError('Choose a template or upload an ontology before extending it.')
                graph = parse_ontology(active.rdf_text)
                extension = form.cleaned_data['rdf_text']
                if not extension.strip():
                    raise OntologyError('Enter Turtle declarations to extend the active ontology.')
                graph += parse_ontology(extension)
            elif mode == 'scratch':
                text = form.cleaned_data['rdf_text']
                if not text.strip():
                    raise OntologyError('Enter Turtle declarations for the new ontology.')
                graph = parse_ontology(text)
            else:
                upload = form.cleaned_data['owl_file']
                if not upload:
                    raise OntologyError('Choose an OWL file to upload.')
                if upload.size > 1024 * 1024:
                    raise OntologyError('OWL upload exceeds the 1 MB limit.')
                try:
                    data = upload.read().decode('utf-8')
                except UnicodeDecodeError as exc:
                    raise OntologyError('OWL upload must be UTF-8 text.') from exc
                fmt = 'xml' if upload.name.lower().endswith(('.owl', '.rdf', '.xml')) else 'turtle'
                graph = parse_ontology(data, fmt)
            if not describe(graph):
                raise OntologyError('Ontology needs at least one class or property declaration.')
        except OntologyError as exc:
            form.add_error(None, str(exc))
        else:
            with transaction.atomic():
                tenant = Tenant.objects.select_for_update().get(pk=tenant.pk)
                number = (OntologyVersion.objects.filter(tenant=tenant).order_by('-number')
                          .values_list('number', flat=True).first() or 0) + 1
                old_ontology = OntologyVersion.objects.filter(tenant=tenant, active=True).first()
                OntologyVersion.objects.filter(tenant=tenant, active=True).update(active=False)
                new_ontology = OntologyVersion.objects.create(tenant=tenant, number=number,
                                               name=form.cleaned_data['name'], source=mode,
                                               rdf_text=graph.serialize(format='turtle'), active=True)
                from .dependencies import notify_ontology_change
                notify_ontology_change(tenant, old_ontology.pk if old_ontology else None, new_ontology.pk)
            return redirect('ontology', slug=slug)
    graph = parse_ontology(active.rdf_text) if active else None
    terms = describe(graph) if graph is not None else []
    graph_nodes, graph_edges = describe_graph(graph) if graph is not None else ([], [])
    return render(request, 'portal/ontology.html', {'tenant': tenant, 'active': active,
                                                      'terms': terms, 'form': form,
                                                      'graph_data': {'nodes': graph_nodes, 'edges': graph_edges}})


@login_required
@require_POST
def index_example(request, slug):
    tenant = member_tenant(request, slug)
    active = OntologyVersion.objects.filter(tenant=tenant, active=True).first()
    if active is None:
        return HttpResponse('Choose an ontology before indexing the example item.', status=409)
    canonical_url = request.build_absolute_uri(reverse('example_source', args=[slug]))
    item = ingest(tenant, active, example_item(canonical_url))
    return redirect('source_revision', slug=slug, item_id=item.pk)


@login_required
def connectors(request, slug):
    tenant = member_tenant(request, slug)
    if not settings.NOESIS_CONNECTORS_ENABLED:
        raise Http404
    installations = ConnectorInstallation.objects.filter(tenant=tenant).order_by('connector_key', 'source_key')
    context = {'tenant': tenant, 'installations': installations,
               'config_json': '{\n  "catalog": "product-releases"\n}'}
    context['connectors'] = registry.all()
    context['load_errors'] = registry.load_errors()
    if request.method == 'POST':
        connector_key = request.POST.get('connector_key', '').strip()
        config_text = request.POST.get('config_json', '{}')
        source_key = request.POST.get('source_key', '').strip()
        try:
            config = json.loads(config_text)
            if connector_key == 'github' and request.POST.get('github_repository', '').strip():
                config = {'repository': request.POST['github_repository'].strip(),
                          'branch': request.POST.get('github_branch', '').strip()}
                token_env = request.POST.get('github_token_env', '').strip()
                if token_env:
                    config['token_env'] = token_env
                config_text = json.dumps(config, indent=2)
            if not isinstance(config, dict):
                raise ConnectorError('Connector configuration must be a JSON object.')
            validate_tenant_credentials(tenant, connector_key, config)
            connector = registry.get(connector_key)
            try:
                discovered = connector.discover_sources(config)
            except Exception as exc:
                logger.exception('Connector discovery failed for %s', connector_key)
                raise ConnectorError(
                    'Source discovery failed. Check connector configuration and server logs.'
                ) from exc
            if not source_key:
                context.update({'selected_connector': connector_key, 'config_json': config_text,
                                'discovered': discovered})
                return render(request, 'portal/connector_setup.html', context)
            if not any(source.key == source_key for source in discovered):
                raise ConnectorError(f'Source {source_key!r} is not present in discovery results.')
            installation = install_source(tenant, connector_key, config, source_key)
            sync_source(installation)
            return redirect('connector_setup', slug=slug)
        except (json.JSONDecodeError, ConnectorError) as exc:
            context.update({'error': str(exc), 'selected_connector': connector_key,
                            'config_json': config_text, 'selected_source_key': source_key})
        except Exception as exc:
            logger.exception('Connector setup failed for %s', connector_key)
            context.update({'error': 'Connector setup failed. Check server logs.',
                            'selected_connector': connector_key, 'config_json': config_text,
                            'selected_source_key': source_key})
    return render(request, 'portal/connector_setup.html', context)


@login_required
@require_POST
def connector_sync(request, slug, installation_id):
    tenant = member_tenant(request, slug)
    if not settings.NOESIS_CONNECTORS_ENABLED:
        raise Http404
    installation = get_object_or_404(ConnectorInstallation, tenant=tenant, pk=installation_id)
    try:
        sync_source(installation)
    except ConnectorError:
        pass  # The tenant-scoped installation stores the actionable error for display.
    return redirect('connector_setup', slug=slug)


@login_required
def example_source(request, slug):
    tenant = member_tenant(request, slug)
    return render(request, 'portal/example_source.html', {
        'tenant': tenant, 'lines': list(enumerate(EXAMPLE_CONTENT.splitlines(), start=1)),
    })
