"""Tenant administrator inspection and policy for the knowledge lifecycle."""
from django import forms
from django.contrib.auth.decorators import login_required
from django.http import HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST
from neo4j.exceptions import Neo4jError, ServiceUnavailable

from .dependency_models import ExtractionRun, ReconsiderationJob
from .entity_models import EntityMention, EntityResolutionEvent
from .evidence_models import EvidencePolicy, SourceLifecycleEvent, SourceState
from .impact import preview_ontology
from .models import MappingProposal, OntologyVersion, SourceRevision
from .ontology import OntologyError
from .views import member_tenant


class EvidencePolicyForm(forms.ModelForm):
    class Meta:
        model = EvidencePolicy
        fields = ['keep_source_snapshots', 'retention_days']
        labels = {'keep_source_snapshots': 'Retain normalized source text snapshots',
                  'retention_days': 'Evidence retention days (blank means no automatic expiry)'}


class ImpactForm(forms.Form):
    rdf_text = forms.CharField(label='Proposed ontology (Turtle)', widget=forms.Textarea)


@login_required
def lifecycle(request, slug):
    tenant = member_tenant(request, slug)
    policy, _ = EvidencePolicy.objects.get_or_create(tenant=tenant)
    form = EvidencePolicyForm(request.POST if request.method == 'POST' else None, instance=policy)
    if request.method == 'POST' and form.is_valid():
        form.save()
        return redirect('lifecycle', slug=slug)
    return render(request, 'portal/lifecycle.html', {
        'tenant': tenant, 'policy_form': form,
        'sources': SourceState.objects.filter(tenant=tenant).select_related('current_revision').order_by('-updated_at'),
        'runs': ExtractionRun.objects.filter(tenant=tenant).select_related('source_revision').order_by('-pk')[:100],
        'jobs': ReconsiderationJob.objects.filter(tenant=tenant).select_related('run').order_by('-pk')[:100],
        'events': SourceLifecycleEvent.objects.filter(tenant=tenant).order_by('-pk')[:100],
        'entity_events': EntityResolutionEvent.objects.filter(tenant=tenant).select_related('decision').order_by('-pk')[:50],
    })


@login_required
def source_lineage(request, slug, item_id):
    tenant = member_tenant(request, slug)
    source = get_object_or_404(SourceRevision, tenant=tenant, pk=item_id)
    return render(request, 'portal/lineage.html', {
        'tenant': tenant, 'item': source,
        'runs': ExtractionRun.objects.filter(tenant=tenant, source_revision=source).prefetch_related('dependencies', 'jobs').order_by('-pk'),
        'proposals': MappingProposal.objects.filter(tenant=tenant, source_revision=source).select_related('reviewed_by', 'provenance__run'),
        'mentions': EntityMention.objects.filter(tenant=tenant, source_id=source.source_id).select_related('canonical_entity'),
        'events': SourceLifecycleEvent.objects.filter(tenant=tenant, source_id=source.source_id).order_by('-pk'),
    })


@login_required
def ontology_impact(request, slug):
    tenant = member_tenant(request, slug)
    active = OntologyVersion.objects.filter(tenant=tenant, active=True).first()
    form = ImpactForm(request.POST if request.method == 'POST' else None,
                      initial={'rdf_text': active.rdf_text if active else ''})
    result = None
    if request.method == 'POST' and form.is_valid():
        try:
            result = preview_ontology(tenant, form.cleaned_data['rdf_text'])
        except OntologyError as exc:
            form.add_error('rdf_text', str(exc))
        except (Neo4jError, ServiceUnavailable):
            form.add_error(None, 'Graph unavailable. Retry the impact preview when it is online.')
    return render(request, 'portal/ontology_impact.html', {'tenant': tenant, 'form': form, 'impact': result})


@login_required
@require_POST
def run_reconsideration(request, slug, job_id):
    from .jobs import run_job
    tenant = member_tenant(request, slug)
    get_object_or_404(ReconsiderationJob, tenant=tenant, pk=job_id)
    try:
        run_job(tenant, job_id, retry_failed=True)
    except (ValueError, RuntimeError, PermissionError, Neo4jError, ServiceUnavailable):
        return HttpResponseBadRequest('Job could not complete. Inspect its status before retrying.')
    return redirect('lifecycle', slug=slug)


@login_required
@require_POST
def delete_evidence_source(request, slug, item_id):
    from .evidence import delete_source
    tenant = member_tenant(request, slug)
    source = get_object_or_404(SourceRevision, tenant=tenant, pk=item_id)
    reason = request.POST.get('reason', '').strip()
    if not reason:
        return HttpResponseBadRequest('A deletion reason is required.')
    try:
        delete_source(tenant, source.source_id, reason=reason)
    except (Neo4jError, ServiceUnavailable):
        return HttpResponseBadRequest('Graph unavailable. Retry deletion when it is online.')
    return redirect('lifecycle', slug=slug)


@login_required
@require_POST
def expire_evidence(request, slug):
    from .evidence import expire_evidence as expire
    tenant = member_tenant(request, slug)
    try:
        expire(tenant)
    except (Neo4jError, ServiceUnavailable):
        return HttpResponseBadRequest('Graph unavailable. Retry expiry when it is online.')
    return redirect('lifecycle', slug=slug)
