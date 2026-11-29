from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from portal.models import Membership, SourceRevision, Tenant
from portal.processing import ProcessingNotApproved, send_source_content


DESTINATIONS = {
    "language": ("Example language processor", "https://models.example/language"),
    "vision": ("Example vision processor", "https://models.example/vision"),
    "embedding": ("Example embedding processor", "https://models.example/embedding"),
}


@override_settings(NOESIS_PROCESSING_DESTINATIONS=DESTINATIONS)
class TenantPortalTests(TestCase):
    def setUp(self):
        self.alice = get_user_model().objects.create_user("alice", password="correct horse battery staple")
        self.bob = get_user_model().objects.create_user("bob", password="correct horse battery staple")
        self.tenant = Tenant.objects.create(name="Acme", slug="acme")
        Membership.objects.create(user=self.alice, tenant=self.tenant)

    def test_another_tenant_admin_cannot_view_or_approve_acme_data(self):
        other = Tenant.objects.create(name="Other", slug="other")
        Membership.objects.create(user=self.bob, tenant=other)
        item = SourceRevision.objects.create(
            tenant=self.tenant, source_id="doc-1", revision="1", title="Private plan",
            content="Acme secret", canonical_url="https://example.com/doc-1",
        )
        self.client.force_login(self.bob)
        self.assertEqual(self.client.get(reverse("tenant_home", args=[self.tenant.slug])).status_code, 404)
        self.assertEqual(self.client.get(reverse("source_revision", args=[self.tenant.slug, item.pk])).status_code, 404)
        self.assertEqual(
            self.client.post(reverse("approve_destination", args=[self.tenant.slug, "language"]), {"url": DESTINATIONS["language"][1]}).status_code,
            404,
        )

    def test_two_members_can_inspect_same_ingested_content(self):
        Membership.objects.create(user=self.bob, tenant=self.tenant)
        item = SourceRevision.objects.create(
            tenant=self.tenant, source_id="doc-1", revision="1", title="Shared plan",
            content="Tenant content", canonical_url="https://example.com/doc-1",
        )
        for user in (self.alice, self.bob):
            self.client.force_login(user)
            response = self.client.get(reverse("source_revision", args=[self.tenant.slug, item.pk]))
            self.assertContains(response, "Tenant content")

    def test_source_content_requires_approval_of_exact_destination(self):
        sent = []
        sender = lambda url, content: sent.append((url, content))
        url = DESTINATIONS["language"][1]
        with self.assertRaises(ProcessingNotApproved):
            send_source_content(self.tenant, "language", "private", url, sender)
        self.assertEqual(sent, [])

        self.client.force_login(self.alice)
        self.assertRedirects(
            self.client.post(reverse("approve_destination", args=[self.tenant.slug, "language"]), {"url": url}),
            reverse("tenant_home", args=[self.tenant.slug]),
        )
        send_source_content(self.tenant, "language", "private", url, sender)
        self.assertEqual(sent, [(url, "private")])
        changed_destinations = {**DESTINATIONS, "language": ("New processor", "https://new.example/language")}
        with override_settings(NOESIS_PROCESSING_DESTINATIONS=changed_destinations):
            with self.assertRaises(ProcessingNotApproved):
                send_source_content(self.tenant, "language", "private", changed_destinations["language"][1], sender)
        with self.assertRaises(ProcessingNotApproved):
            send_source_content(self.tenant, "language", "private", "https://changed.example", sender)
        with self.assertRaises(ProcessingNotApproved):
            send_source_content(self.tenant, "vision", "private", DESTINATIONS["vision"][1], sender)
        other = Tenant.objects.create(name="Other", slug="other")
        with self.assertRaises(ProcessingNotApproved):
            send_source_content(other, "language", "private", url, sender)
        self.assertEqual(len(sent), 1)
        self.client.post(reverse("revoke_destination", args=[self.tenant.slug, "language"]))
        with self.assertRaises(ProcessingNotApproved):
            send_source_content(self.tenant, "language", "private", url, sender)
        self.assertEqual(len(sent), 1)

    def test_stale_approval_form_cannot_approve_unseen_url(self):
        self.client.force_login(self.alice)
        shown_url = DESTINATIONS["language"][1]
        changed = {**DESTINATIONS, "language": ("New processor", "https://new.example/language")}
        with override_settings(NOESIS_PROCESSING_DESTINATIONS=changed):
            response = self.client.post(reverse("approve_destination", args=[self.tenant.slug, "language"]), {"url": shown_url})
            self.assertEqual(response.status_code, 409)
            with self.assertRaises(ProcessingNotApproved):
                send_source_content(self.tenant, "language", "private", changed["language"][1], lambda *_: None)

    def test_signup_create_tenant_and_join_by_code(self):
        response = self.client.post(reverse("signup"), {
            "username": "carol", "password1": "long safe password 123!", "password2": "long safe password 123!",
        })
        self.assertRedirects(response, reverse("tenant_list"))
        response = self.client.post(reverse("tenant_create"), {"name": "New Tenant", "slug": "new-tenant"})
        self.assertEqual(response.status_code, 200)
        code = response.context["join_code"]
        self.client.logout()
        self.client.force_login(self.bob)
        response = self.client.post(reverse("tenant_join"), {"slug": "new-tenant", "code": code})
        self.assertRedirects(response, reverse("tenant_home", args=["new-tenant"]))

    def test_invalid_join_code_does_not_grant_membership(self):
        self.client.force_login(self.bob)
        response = self.client.post(reverse("tenant_join"), {"slug": "acme", "code": "wrong"})
        self.assertContains(response, "invalid")
        self.assertEqual(self.client.get(reverse("tenant_home", args=["acme"])).status_code, 404)
