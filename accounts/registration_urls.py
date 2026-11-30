from django.urls import path
from . import registration_views as rv

urlpatterns = [
    # Auth enhancements
    path('send-otp/', rv.send_otp_v2),
    path('login/otp/', rv.login_with_otp_v2),

    # Role management
    path('roles/', rv.my_roles),
    path('roles/apply/', rv.apply_for_role),
    path('roles/applications/', rv.my_role_applications),

    # Registration profiles
    path('register/farmer/', rv.farmer_registration),
    path('register/dealer/', rv.dealer_registration),
    path('register/fpo/', rv.fpo_registration),
    path('register/seller/', rv.seller_registration),
    path('register/buyer/', rv.buyer_registration),
    path('register/operator/', rv.operator_registration),

    # Documents
    path('documents/', rv.registration_documents),
    path('documents/review/', rv.review_document),

    # Profile summary
    path('profiles/', rv.my_profiles),

    # Admin
    path('admin/registrations/', rv.admin_registrations),
    path('admin/registrations/approve/', rv.admin_approve_registration),
    path('admin/registrations/detail/', rv.admin_registration_detail),
    path('admin/roles/applications/', rv.admin_role_applications),
    path('admin/roles/suspend/', rv.admin_suspend_role),
]
