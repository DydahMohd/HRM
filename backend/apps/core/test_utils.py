from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from apps.accounts.models import CustomUser, Membership, MembershipRole
from apps.departments.models import Department
from apps.employees.models import Employee
from apps.organizations.models import Organization, OrganizationSettings
from apps.permissions.models import Role


def create_organization(name="Northstar", slug="northstar"):
    organization = Organization.objects.create(name=name, slug=slug)
    OrganizationSettings.objects.create(organization=organization)
    return organization


def create_member(organization, email, role_code, first_name="Test", last_name="User"):
    user = CustomUser.objects.create_user(
        email=email,
        password="T3st-Password-Only-For-Suites!",
        first_name=first_name,
        last_name=last_name,
    )
    membership = Membership.objects.create(organization=organization, user=user)
    role = Role.objects.get(code=role_code)
    MembershipRole.objects.create(
        organization=organization,
        membership=membership,
        role=role,
    )
    return user, membership


def authenticated_client(user, organization):
    refresh = RefreshToken.for_user(user)
    refresh["organization_id"] = str(organization.pk)
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {refresh.access_token}")
    return client


def create_employee(
    organization,
    employee_number,
    *,
    status=Employee.Status.ACTIVE,
    hire_date=None,
    department=None,
    user=None,
    manager=None,
):
    from datetime import date

    return Employee.objects.create(
        organization=organization,
        employee_number=employee_number,
        first_name="Sample",
        last_name=employee_number,
        hire_date=hire_date or date.today(),
        status=status,
        department=department,
        user=user,
        manager=manager,
    )


def create_department(organization, name="People", code="people"):
    return Department.objects.create(
        organization=organization,
        name=name,
        code=code,
    )
