"""Tenant-private manual document ingestion and evidence access."""

import hashlib
import logging
import uuid
from pathlib import Path

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import FileResponse, Http404, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from .connectors.api import ContentChunk, SourceItem
from .document_ingestion import parse_document
from .forms import DocumentUploadForm
from .ingestion import ingest
from .models import OntologyVersion, SourceRevision, UploadedDocument
from .views import member_tenant

logger = logging.getLogger(__name__)


def _index_document(request, document, data, *, propose_mappings):
    tenant = document.tenant
    ontology = OntologyVersion.objects.filter(tenant=tenant, active=True).first()
    if ontology is None:
        raise ValueError('Activate an ontology before indexing documents.')
    parsed = parse_document(document.original_name, data)
    canonical_url = request.build_absolute_uri(reverse('document_detail', args=[tenant.slug, document.id]))
    chunks = tuple(ContentChunk(f'line-{number}', line, f'{canonical_url}#L{number}',
                                {'page': page} if page is not None else {})
                   for number, (line, page) in enumerate(zip(parsed.lines, parsed.pages), 1))
    item = SourceItem(
        source_id=document.source_id, revision=hashlib.sha256(data).hexdigest(),
        title=document.original_name, content=parsed.content, canonical_url=canonical_url,
        metadata={'source_label': document.source_label, 'source_url': document.source_url,
                  'original_name': document.original_name, 'media_type': parsed.media_type,
                  'line_pages': parsed.pages}, chunks=chunks,
    )
    revision = ingest(tenant, ontology, item, connector_key='upload', source_key='manual', extract=False)
    document.status = 'ready'
    document.media_type = parsed.media_type
    document.save(update_fields=['status', 'media_type'])
    if propose_mappings:
        from .mapping import generate_proposals
        try:
            generate_proposals(tenant, ontology, item, chunks)
        except Exception:
            logger.exception('Ontology mapping failed for uploaded document %s', document.id)
            messages.warning(request, 'Document indexed. Ontology mapping could not finish; retry it from the content page.')
        else:
            messages.success(request, 'Document indexed and ontology mappings proposed.')
    else:
        messages.success(request, 'Document indexed. You can propose ontology mappings from its content page.')
    return revision


@login_required
def document_upload(request, slug):
    tenant = member_tenant(request, slug)
    ontology = OntologyVersion.objects.filter(tenant=tenant, active=True).first()
    form = DocumentUploadForm(request.POST or None, request.FILES or None)
    if request.method == 'POST' and ontology and form.is_valid():
        upload = form.cleaned_data['file']
        name = Path(upload.name).name[:255]
        data = upload.read()
        try:
            parsed = parse_document(name, data)
        except ValueError as exc:
            form.add_error('file', str(exc))
        else:
            document_id = uuid.uuid4()
            upload.seek(0)
            document = UploadedDocument.objects.create(
                id=document_id, tenant=tenant, uploaded_by=request.user, original_name=name,
                file=upload, media_type=parsed.media_type, source_id=f'upload:{document_id}',
                source_label=form.cleaned_data['source_label'], source_url=form.cleaned_data['source_url'],
            )
            try:
                _index_document(request, document, data,
                                propose_mappings=form.cleaned_data['propose_mappings'])
            except Exception:
                logger.exception('Indexing failed for uploaded document %s', document.id)
                document.status = 'failed'
                document.save(update_fields=['status'])
                messages.error(request, 'The document was saved but indexing failed. Retry after checking the graph and model services.')
            return redirect('document_detail', slug=slug, document_id=document.id)
    return render(request, 'portal/document_upload.html', {
        'tenant': tenant, 'ontology': ontology, 'form': form,
        'documents': UploadedDocument.objects.filter(tenant=tenant).exclude(status='deleted').order_by('-created_at')[:50],
    })


@login_required
def document_detail(request, slug, document_id):
    tenant = member_tenant(request, slug)
    document = get_object_or_404(UploadedDocument, tenant=tenant, pk=document_id)
    if document.status == 'deleted':
        raise Http404
    revision = SourceRevision.objects.filter(tenant=tenant, source_id=document.source_id, deleted=False).order_by('-pk').first()
    pages = revision.metadata.get('line_pages', []) if revision else []
    lines = [{'number': number, 'text': text, 'page': pages[number - 1] if len(pages) >= number else None}
             for number, text in enumerate(revision.content.splitlines(), 1)] if revision else []
    return render(request, 'portal/document_detail.html', {
        'tenant': tenant, 'document': document, 'revision': revision, 'lines': lines,
    })


@login_required
def document_download(request, slug, document_id):
    tenant = member_tenant(request, slug)
    document = get_object_or_404(UploadedDocument, tenant=tenant, pk=document_id)
    if document.status == 'deleted' or not document.file:
        raise Http404
    try:
        response = FileResponse(document.file.open('rb'), as_attachment=True,
                                filename=document.original_name, content_type=document.media_type)
        response['Cache-Control'] = 'private, no-store'
        response['X-Content-Type-Options'] = 'nosniff'
        return response
    except FileNotFoundError as exc:
        raise Http404 from exc


@login_required
@require_POST
def document_retry(request, slug, document_id):
    tenant = member_tenant(request, slug)
    document = get_object_or_404(UploadedDocument, tenant=tenant, pk=document_id, status='failed')
    try:
        with document.file.open('rb') as stored:
            data = stored.read()
        _index_document(request, document, data, propose_mappings=True)
    except Exception:
        logger.exception('Retry failed for uploaded document %s', document.id)
        return HttpResponseBadRequest('Indexing still failed. Check the graph and model services before retrying.')
    return redirect('document_detail', slug=slug, document_id=document.id)
