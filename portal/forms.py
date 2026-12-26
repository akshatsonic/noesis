from django import forms
from django.contrib.auth.forms import UserCreationForm

from .models import Tenant


class SignupForm(UserCreationForm):
    pass


class TenantForm(forms.ModelForm):
    class Meta:
        model = Tenant
        fields = ['name', 'slug']


class OntologyForm(forms.Form):
    mode = forms.ChoiceField(choices=[('template', 'Use provided template'),
                                      ('extend', 'Extend active ontology'),
                                      ('upload', 'Upload OWL ontology'),
                                      ('scratch', 'Start from scratch')])
    name = forms.CharField(max_length=120)
    rdf_text = forms.CharField(required=False, widget=forms.Textarea,
                               help_text='Turtle declarations for extension or a scratch ontology.')
    owl_file = forms.FileField(required=False, help_text='Turtle (.ttl) or RDF/XML (.owl, .rdf, .xml); 1 MB maximum.')


class DocumentUploadForm(forms.Form):
    file = forms.FileField(label='Document', help_text='PDF, DOCX, Markdown, or UTF-8 text; 10 MB maximum.')
    source_label = forms.CharField(max_length=120, required=False,
        help_text='Optional source name, such as Product documentation or Google Drive.')
    source_url = forms.URLField(max_length=1000, required=False,
        help_text='Optional link to the document in its original system.')
    propose_mappings = forms.BooleanField(required=False, initial=True,
        label='Propose ontology mappings after upload')

    def clean_file(self):
        from .document_ingestion import MAX_UPLOAD_BYTES
        upload = self.cleaned_data['file']
        if upload.size > MAX_UPLOAD_BYTES:
            raise forms.ValidationError('The document must be no larger than 10 MB.')
        return upload
