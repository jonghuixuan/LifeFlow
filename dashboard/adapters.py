from allauth.socialaccount.adapter import DefaultSocialAccountAdapter
from allauth.account.models import EmailAddress
from django.contrib.auth import get_user_model


class CustomSocialAccountAdapter(DefaultSocialAccountAdapter):
    def pre_social_login(self, request, sociallogin):
        # Skip if this Google account is already linked
        if sociallogin.is_existing:
            return

        email = sociallogin.user.email
        if not email:
            return

        User = get_user_model()
        try:
            # Match existing user case-insensitively
            user = User.objects.get(email__iexact=email)
            sociallogin.connect(request, user)

            # Ensure allauth recognizes the email as verified
            email_address, _ = EmailAddress.objects.get_or_create(
                user=user,
                email=user.email,
                defaults={'primary': True, 'verified': True},
            )
            if not email_address.verified:
                email_address.verified = True
                email_address.save()
        except User.DoesNotExist:
            pass