from django.contrib.auth.backends import ModelBackend
from django.db.models import Q
from .models import User


class UsuarioOCorreoBackend(ModelBackend):
    """Permite iniciar sesión con el nombre de usuario o con el correo (sin importar mayúsculas)."""

    def authenticate(self, request, username=None, password=None, **kwargs):
        if not username or not password:
            return None
        texto = username.strip()
        usuario = (User.objects.filter(Q(username__iexact=texto) | Q(email__iexact=texto))
                   .order_by('id').first())
        if usuario is None:
            User().set_password(password)  # tarda lo mismo aunque el usuario no exista
            return None
        if usuario.check_password(password) and self.user_can_authenticate(usuario):
            return usuario
        return None
