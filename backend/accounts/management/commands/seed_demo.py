"""Small, self-contained rental history for a local walkthrough."""
from datetime import timedelta
from uuid import UUID

from dateutil.relativedelta import relativedelta
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.utils import timezone

from accounts.models import User
from agreements.models import Agreement
from applications.models import Application
from chat.models import ChatMessage, Conversation
from maintenance.models import MaintenanceRequest
from properties.models import Property, PropertyPhoto, SavedProperty
from rent_payments.models import RentPayment
from utilities.models import UtilityBill, UtilityMeterReading


DEMO_PASSWORD = 'TenantPlus-Demo-26!'
DEMO_USERS = (
    (UUID('b23151e7-b940-4610-b2f4-a5231a8557c1'), 'tenant@example.test', 'Asha Rai', 'tenant'),
    (UUID('b23151e7-b940-4610-b2f4-a5231a8557c2'), 'landlord@example.test', 'Niraj Joshi', 'landlord'),
)


class Command(BaseCommand):
    help = 'Create fictional tenant and landlord data once for a local SQLite demo.'

    @transaction.atomic
    def handle(self, *args, **options):
        if not settings.DEBUG or connection.vendor != 'sqlite':
            raise CommandError('Demo data is only available with DEBUG=True and SQLite.')

        if all(User.objects.filter(pk=pk, email=email, role=role).exists()
               for pk, email, _, role in DEMO_USERS):
            self.stdout.write('Demo already installed. Existing data left unchanged.')
            return
        for pk, email, _, _ in DEMO_USERS:
            if User.objects.filter(email__iexact=email).exists() or User.objects.filter(pk=pk).exists():
                raise CommandError('A demo account conflicts with existing data. Use a fresh local database.')

        tenant, landlord = [
            User.objects.create_user(
                id=pk, email=email, full_name=name, role=role, password=DEMO_PASSWORD,
                is_verified=True, is_email_verified=True,
            )
            for pk, email, name, role in DEMO_USERS
        ]

        def listing(title, location, district, rent, room_type, photo, description, available=True):
            municipality = {'Kathmandu': 'Kathmandu', 'Lalitpur': 'Lalitpur', 'Kaski': 'Pokhara'}[district]
            place = Property.objects.create(
                landlord=landlord, title=title, description=description, room_type=room_type,
                rent_amount=rent, furnishing_status='furnished', is_available=available,
                province='Gandaki Province' if district == 'Kaski' else 'Bagmati Province',
                district=district, municipality=municipality, tole=location, ward_no='3',
                address=f'{location}, {municipality}', verification_status='verified',
            )
            PropertyPhoto.objects.create(property=place, photo_url=photo)
            return place

        home = listing(
            'Balcony flat in Boudha', 'Boudha', 'Kathmandu', 24000, 'flat', '/hero_apartment.png',
            'A two-bedroom home with a balcony, a bright kitchen and space to work.', available=False,
        )
        applied = listing(
            'Two rooms with a shared lounge', 'Pulchowk', 'Lalitpur', 16500, 'double',
            '/demo/1522708323590-d24dbb6b0267.jpg',
            'Two private rooms with a shared kitchen, close to the bus stop and campus.',
        )
        listing(
            'Garden house near the lake', 'Lakeside', 'Kaski', 54000, 'house',
            '/demo/1564013799919-ab600027ffc6.jpg',
            'A detached home with three bedrooms, covered parking and a sunny outdoor terrace.',
        )
        saved = listing(
            'Furnished room with a study nook', 'Baneshwor', 'Kathmandu', 12000, 'single',
            '/demo/1502672260266-1c1ef2d93688.jpg',
            'A quiet room for one with a desk, a bookshelf and access to a shared kitchen.',
        )
        listing(
            'Sunlit two-bedroom flat', 'Jhamsikhel', 'Lalitpur', 32000, 'flat',
            '/demo/1560448204-e02f11c3d0e2.jpg',
            'An airy corner flat with a separate dining area, two bathrooms and a balcony.',
        )
        SavedProperty.objects.create(tenant=tenant, property=saved)
        now = timezone.now()
        today = timezone.localdate(now)
        month = today.replace(day=1)
        start = month - relativedelta(months=2)
        accepted = Application.objects.create(
            tenant=tenant, property=home, status='accepted', accepted_at=now - relativedelta(months=2),
            message='The space for a home office looks perfect.',
        )
        Application.objects.create(
            tenant=tenant, property=applied, offered_rent_amount=16000,
            message='I am looking for a place closer to campus. Would you consider a one-year lease?',
        )
        lease = Agreement.objects.create(
            tenant=tenant, landlord=landlord, property=home, application=accepted,
            start_date=start, end_date=start + relativedelta(years=1) - timedelta(days=1),
            rent_amount=home.rent_amount, advance_amount=home.rent_amount, advance_payment_status='paid',
            tenant_acknowledged=True, landlord_acknowledged=True, signed_doc_status='acknowledged',
        )
        for offset in (2, 1):
            paid_month = month - relativedelta(months=offset)
            RentPayment.objects.create(
                agreement=lease, amount=home.rent_amount, payment_month=paid_month,
                paid_at=now.replace(day=1) - relativedelta(months=offset), notes='Sample payment',
            )
        bill = UtilityBill.objects.create(
            agreement=lease, billing_month=month, total_amount=home.rent_amount + 1800,
            due_date=today + timedelta(days=5),
        )
        for kind, previous, current in [('electricity', 720, 795), ('water', 150, 156), ('internet', 0, 600)]:
            UtilityMeterReading.objects.create(
                bill=bill, agreement=lease, utility_type=kind, previous_reading=previous,
                current_reading=current, reading_date=today,
            )
        MaintenanceRequest.objects.create(
            tenant=tenant, property=home, title='Kitchen tap is dripping',
            description='The tap still drips when fully closed. Mornings work best for a visit.',
            status='in_progress',
        )
        chat = Conversation.objects.create(tenant=tenant, landlord=landlord, property=home)
        ChatMessage.objects.create(
            conversation=chat, sender=tenant, recipient=landlord, is_read=True,
            content='I opened a maintenance ticket for the kitchen tap. Could someone visit this week?',
        )
        ChatMessage.objects.create(
            conversation=chat, sender=landlord, recipient=tenant,
            content='The plumber can come tomorrow at 10 am. Would that work for you?',
        )
        self.stdout.write(self.style.SUCCESS('Created local demo accounts, five properties and a rental history.'))
