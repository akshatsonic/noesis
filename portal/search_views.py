import logging

from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from neo4j.exceptions import Neo4jError, ServiceUnavailable

from .search import search as retrieve
from .views import member_tenant

logger = logging.getLogger(__name__)


@login_required
def search(request, slug):
    tenant = member_tenant(request, slug)
    question = request.GET.get('q', '').strip()
    result = None
    error = ''
    if question:
        try:
            result = retrieve(tenant, question)
        except ValueError as exc:
            error = str(exc)
        except (ServiceUnavailable, Neo4jError):
            logger.exception('Search graph is unavailable')
            error = 'Search is temporarily unavailable. Check that the graph database is running.'
    return render(request, 'portal/search.html', {
        'tenant': tenant, 'question': question, 'result': result, 'error': error,
    })
