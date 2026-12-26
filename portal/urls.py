from django.contrib.auth import views as auth_views
from django.urls import path

from . import views, review_views, search_views, mapping_views, lifecycle_views

urlpatterns = [
    path('t/<slug:slug>/lifecycle/', lifecycle_views.lifecycle, name='lifecycle'),
    path('t/<slug:slug>/lifecycle/jobs/<int:job_id>/run/', lifecycle_views.run_reconsideration, name='run_reconsideration'),
    path('t/<slug:slug>/lifecycle/expiry/', lifecycle_views.expire_evidence, name='expire_evidence'),
    path('t/<slug:slug>/ontology/impact/', lifecycle_views.ontology_impact, name='ontology_impact'),
    path('t/<slug:slug>/content/<int:item_id>/lineage/', lifecycle_views.source_lineage, name='source_lineage'),
    path('t/<slug:slug>/content/<int:item_id>/delete/', lifecycle_views.delete_evidence_source, name='delete_evidence_source'),
    path('t/<slug:slug>/mappings/', mapping_views.mapping_queue, name='mapping_queue'),
    path('t/<slug:slug>/mappings/<int:proposal_id>/review/', mapping_views.mapping_action, name='mapping_action'),
    path('t/<slug:slug>/content/<int:item_id>/extract/', mapping_views.extract_source, name='extract_source'),
    path('t/<slug:slug>/review/', review_views.review_queue, name='review_queue'),
    path('t/<slug:slug>/review/action/', review_views.review_action, name='review_action'),
    path('t/<slug:slug>/search/', search_views.search, name='search'),
    path('', views.index, name='index'),
    path('signup/', views.signup, name='signup'),
    path('login/', auth_views.LoginView.as_view(template_name='portal/login.html'), name='login'),
    path('logout/', auth_views.LogoutView.as_view(), name='logout'),
    path('tenants/', views.tenant_list, name='tenant_list'),
    path('tenants/create/', views.tenant_create, name='tenant_create'),
    path('tenants/join/', views.tenant_join, name='tenant_join'),
    path('t/<slug:slug>/', views.tenant_home, name='tenant_home'),
    path('t/<slug:slug>/destinations/<str:kind>/approve/', views.approve_destination, name='approve_destination'),
    path('t/<slug:slug>/destinations/<str:kind>/revoke/', views.revoke_destination, name='revoke_destination'),
    path('t/<slug:slug>/join-code/', views.rotate_join_code, name='rotate_join_code'),
    path('t/<slug:slug>/content/', views.source_list, name='source_list'),
    path('t/<slug:slug>/content/<int:item_id>/', views.source_revision, name='source_revision'),
    path('t/<slug:slug>/content/<int:item_id>/source/', views.source_original, name='source_original'),
    path('t/<slug:slug>/ontology/', views.ontology, name='ontology'),
    path('t/<slug:slug>/example/index/', views.index_example, name='index_example'),
    path('t/<slug:slug>/example/source/', views.example_source, name='example_source'),
    path('t/<slug:slug>/connectors/', views.connectors, name='connector_setup'),
    path('t/<slug:slug>/connectors/<int:installation_id>/sync/', views.connector_sync, name='connector_sync'),
]
