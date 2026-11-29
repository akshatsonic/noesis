from django import forms
from django.contrib.auth.forms import UserCreationForm

from .models import Tenant


class SignupForm(UserCreationForm):
    pass


class TenantForm(forms.ModelForm):
    class Meta:
        model = Tenant
        fields = ['name', 'slug']
