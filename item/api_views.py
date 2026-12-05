import logging
import re

from django.db import DatabaseError
from django.db.models import Exists, OuterRef
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from transaction.models import Transaksi

from .models import Item, ItemImage
from .serializers import (
    ItemDetailSerializer,
    ItemListSerializer,
    ItemWriteSerializer,
)
from .views import LOCKED_MESSAGE, _has_payment_info

logger = logging.getLogger(__name__)

PENDING_TX_STATUSES = [
    'menunggu_verifikasi',
    'menunggu_pembayaran',
    'menunggu_pengambilan',
    'menunggu_konfirmasi',
]


def _fail(message, http_status, **extra):
    """Respons error seragam: {"status": false, "message": "...", ...}."""
    return Response({'status': False, 'message': message, **extra}, status=http_status)


def _need_login(request):
    if getattr(request.user, 'is_authenticated', False):
        return None
    return _fail('Login diperlukan.', status.HTTP_401_UNAUTHORIZED)


def with_display_status(queryset):
    """Anotasi status dinamis lewat subquery, menggantikan 2 query per barang."""
    return queryset.annotate(
        has_approved_tx=Exists(
            Transaksi.objects.filter(barang=OuterRef('pk'), status='disetujui')
        ),
        has_pending_tx=Exists(
            Transaksi.objects.filter(
                barang=OuterRef('pk'),
                status__in=PENDING_TX_STATUSES,
            )
        ),
    )


def _base_queryset():
    return with_display_status(
        Item.objects.select_related('owner__profile').prefetch_related('images')
    )


def _get_item(pk):
    return _base_queryset().filter(pk=pk).first()


def _detail_response(request, item, message, http_status=status.HTTP_200_OK):
    refreshed = _get_item(item.pk) or item
    data = ItemDetailSerializer(refreshed, context={'request': request}).data
    return Response({'status': True, 'message': message, 'item': data}, status=http_status)


def _list_response(request, queryset):
    data = ItemListSerializer(queryset, many=True, context={'request': request}).data
    return Response({'status': True, 'count': len(data), 'items': data})


@api_view(['GET', 'POST'])
@permission_classes([AllowAny])
def item_collection(request):
    if request.method == 'GET':
        try:
            items = _base_queryset().filter(status='tersedia')
            errors = {}

            owner = (request.query_params.get('owner') or '').strip()
            if owner:
                if re.fullmatch(r'[0-9]+', owner):
                    items = items.filter(owner_id=int(owner))
                else:
                    errors['owner'] = ['owner harus berupa id user (angka).']

            category = (request.query_params.get('category') or '').strip()
            if category:
                if category in dict(Item.CATEGORY_CHOICES):
                    items = items.filter(category=category)
                else:
                    errors['category'] = ['Kategori tidak dikenal.']

            if errors:
                return _fail(
                    'Parameter tidak valid.',
                    status.HTTP_400_BAD_REQUEST,
                    errors=errors,
                )
            return _list_response(request, items)
        except DatabaseError:
            logger.exception('DatabaseError saat mengambil daftar item')
            return _fail(
                'Gagal memuat data barang dari database.',
                status.HTTP_500_INTERNAL_SERVER_ERROR,
            )
        except Exception:
            logger.exception('Error tak terduga di item_collection GET')
            return _fail(
                'Terjadi kesalahan pada server saat memuat barang.',
                status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    # POST
    if (denied := _need_login(request)):
        return denied
    if not _has_payment_info(request.user):
        return _fail(
            'Lengkapi info pembayaran (bank/e-wallet) di profilmu dulu sebelum menambah barang.',
            status.HTTP_403_FORBIDDEN,
            code='payment_info_required',
        )

    serializer = ItemWriteSerializer(data=request.data, context={'request': request})
    if not serializer.is_valid():
        return _fail(
            'Data tidak valid.',
            status.HTTP_400_BAD_REQUEST,
            errors=serializer.errors,
        )

    try:
        item = serializer.save()
        return _detail_response(
            request,
            item,
            'Barang berhasil ditambahkan.',
            status.HTTP_201_CREATED,
        )
    except Exception:
        logger.exception('Gagal menyimpan item baru')
        return _fail(
            'Gagal menyimpan barang baru.',
            status.HTTP_500_INTERNAL_SERVER_ERROR,
        )


@api_view(['GET'])
@permission_classes([AllowAny])
def my_items_api(request):
    if (denied := _need_login(request)):
        return denied
    try:
        return _list_response(request, _base_queryset().filter(owner=request.user))
    except Exception:
        logger.exception('Gagal mengambil daftar barang milik user')
        return _fail(
            'Gagal memuat etalase barangmu.',
            status.HTTP_500_INTERNAL_SERVER_ERROR,
        )


@api_view(['GET', 'PUT', 'PATCH', 'DELETE'])
@permission_classes([AllowAny])
def item_detail_api(request, pk):
    if request.method != 'GET' and (denied := _need_login(request)):
        return denied

    item = _get_item(pk)
    if item is None:
        return _fail('Barang tidak ditemukan.', status.HTTP_404_NOT_FOUND)

    if request.method == 'GET':
        return _detail_response(request, item, 'OK')

    if item.owner_id != request.user.id:
        return _fail('Kamu bukan pemilik barang ini.', status.HTTP_403_FORBIDDEN)

    if item.is_locked:
        return _fail(LOCKED_MESSAGE, status.HTTP_409_CONFLICT, code='item_locked')

    if request.method == 'DELETE':
        try:
            item.delete()
            return Response({'status': True, 'message': 'Barang berhasil dihapus.'})
        except Exception:
            logger.exception('Gagal menghapus item %s', pk)
            return _fail(
                'Gagal menghapus barang.',
                status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    serializer = ItemWriteSerializer(
        item,
        data=request.data,
        partial=(request.method == 'PATCH'),
        context={'request': request},
    )
    if not serializer.is_valid():
        return _fail(
            'Data tidak valid.',
            status.HTTP_400_BAD_REQUEST,
            errors=serializer.errors,
        )

    try:
        serializer.save()
        return _detail_response(request, item, 'Barang berhasil diperbarui.')
    except Exception:
        logger.exception('Gagal memperbarui item %s', pk)
        return _fail(
            'Gagal memperbarui barang.',
            status.HTTP_500_INTERNAL_SERVER_ERROR,
        )


@api_view(['DELETE'])
@permission_classes([AllowAny])
def item_image_delete_api(request, pk, image_id):
    if (denied := _need_login(request)):
        return denied
    item = Item.objects.filter(pk=pk).first()
    if item is None:
        return _fail('Barang tidak ditemukan.', status.HTTP_404_NOT_FOUND)
    if item.owner_id != request.user.id:
        return _fail('Kamu bukan pemilik barang ini.', status.HTTP_403_FORBIDDEN)
    if item.is_locked:
        return _fail(LOCKED_MESSAGE, status.HTTP_409_CONFLICT, code='item_locked')
    image = ItemImage.objects.filter(pk=image_id, item=item).first()
    if image is None:
        return _fail('Foto tidak ditemukan.', status.HTTP_404_NOT_FOUND)

    try:
        image.image.delete(save=False)
        image.delete()
        return Response({'status': True, 'message': 'Foto berhasil dihapus.'})
    except Exception:
        logger.exception('Gagal menghapus foto %s pada item %s', image_id, pk)
        return _fail(
            'Gagal menghapus foto barang.',
            status.HTTP_500_INTERNAL_SERVER_ERROR,
        )