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
