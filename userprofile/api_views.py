from django.contrib.auth import authenticate, login, logout
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from .forms import RegisterForm


def _user_payload(user):
    return {"id": user.id, "username": user.username, "email": user.email}


@api_view(["POST"])
@permission_classes([AllowAny])
def api_register(request):
    form = RegisterForm(request.data)
    if not form.is_valid():
        return Response({
            "status": False,
            "message": "Registrasi gagal.",
            "errors": {k: list(v) for k, v in form.errors.items()},
        }, status=400)
    user = form.save()
    login(request, user)
    return Response({
        "status": True,
        "message": "Registrasi berhasil.",
        "username": user.username,
        "user": _user_payload(user),
    }, status=201)


@api_view(["POST"])
@permission_classes([AllowAny])
def api_login(request):
    user = authenticate(
        request,
        username=request.data.get("username", ""),
        password=request.data.get("password", ""),
    )
    if user is None:
        return Response({
            "status": False,
            "message": "Username atau password salah, atau akun tidak aktif.",
        }, status=401)
    login(request, user)
    return Response({
        "status": True,
        "message": "Login berhasil.",
        "username": user.username,
        "user": _user_payload(user),
    })


@api_view(["POST"])
@permission_classes([AllowAny])
def api_logout(request):
    logout(request)
    return Response({"status": True, "message": "Logout berhasil."})


@api_view(["GET"])
@permission_classes([AllowAny])
def api_status(request):
    if request.user.is_authenticated:
        return Response({"status": True, "is_authenticated": True,
                         "user": _user_payload(request.user)})
    return Response({"status": True, "is_authenticated": False})