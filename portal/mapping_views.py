from django.contrib.auth.decorators import login_required
from django import forms
from django.http import HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST
from neo4j.exceptions import Neo4jError, ServiceUnavailable

from .mapping import decide, auto_approve
from .models import MappingProposal
from .views import member_tenant


class ThresholdForm(forms.Form):
    threshold = forms.FloatField(min_value=0, max_value=1, initial=.9)


@login_required
def mapping_queue(request, slug):
    tenant = member_tenant(request, slug)
    form = ThresholdForm(request.POST if request.method == 'POST' else None,
                         initial={'threshold': tenant.mapping_confidence_threshold})
    if request.method == 'POST' and form.is_valid():
        tenant.mapping_confidence_threshold = form.cleaned_data['threshold']
        tenant.save(update_fields=['mapping_confidence_threshold'])
        try:
            for proposal in MappingProposal.objects.filter(tenant=tenant, status='pending'):
                try:
                    auto_approve(proposal)
                except ValueError:
                    proposal.status = 'stale'
                    proposal.save(update_fields=['status'])
        except (Neo4jError, ServiceUnavailable):
            form.add_error(None, 'Threshold saved. Graph unavailable; retry to process remaining proposals.')
        else:
            return redirect('mapping_queue', slug=slug)
    return render(request, 'portal/mapping.html', {'tenant': tenant,
        'threshold_form': form,
        'proposals': MappingProposal.objects.filter(tenant=tenant).select_related('source_revision', 'ontology_version').order_by('-pk')})


@login_required
@require_POST
def mapping_action(request, slug, proposal_id):
    tenant = member_tenant(request, slug)
    proposal = get_object_or_404(MappingProposal, tenant=tenant, pk=proposal_id)
    try:
        decide(proposal, request.user, request.POST.get('action', ''), request.POST.get('reason', ''))
    except (ValueError, Neo4jError, ServiceUnavailable) as exc:
        return HttpResponseBadRequest(str(exc) if isinstance(exc, ValueError) else 'Graph unavailable; retry the review action.')
    return redirect('mapping_queue', slug=slug)


@login_required
@require_POST
def extract_source(request, slug, item_id):
    from .connectors.api import SourceItem, ContentChunk
    from .mapping import generate_proposals
    from .models import SourceRevision, OntologyVersion
    tenant = member_tenant(request, slug)
    row = get_object_or_404(SourceRevision, tenant=tenant, pk=item_id, deleted=False)
    ontology = OntologyVersion.objects.filter(tenant=tenant, active=True).first()
    if ontology is None or row.ontology_version_id != ontology.pk:
        return HttpResponseBadRequest('Reingest this source with the active ontology before extraction.')
    item = SourceItem(row.source_id, row.revision, row.title, row.content, row.canonical_url)
    chunks = (tuple(ContentChunk(**chunk) for chunk in row.metadata.get('_chunks', [])) or
              tuple(ContentChunk(str(n), text, f'{row.canonical_url}#L{n}')
                    for n, text in enumerate(row.content.splitlines(), 1) if text.strip()))
    try:
        generate_proposals(tenant, ontology, item, chunks)
    except (ValueError, RuntimeError, PermissionError) as exc:
        return HttpResponseBadRequest(str(exc))
    return redirect('mapping_queue', slug=slug)
