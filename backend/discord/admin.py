from django import forms
from django.conf import settings
from django.contrib import admin, messages

from eveonline.helpers.characters import user_primary_character

from .forms import DiscordChannelAdminForm
from .guilds import sync_discord_guilds
from .models import (
    DiscordChannel,
    DiscordChannelSubscription,
    DiscordGuild,
    DiscordRole,
    DiscordUser,
)
from .subscriptions import boards


@admin.register(DiscordUser)
class DiscordUserAdmin(admin.ModelAdmin):
    list_display = ("discord_tag", "nickname", "primary_eve_character", "id")
    search_fields = ("discord_tag", "nickname", "id")

    def primary_eve_character(self, obj):
        return user_primary_character(obj.user)


@admin.register(DiscordRole)
class DiscordRoleAdmin(admin.ModelAdmin):
    list_display = ("role_id", "name")
    search_fields = ("role_id", "name")


@admin.register(DiscordGuild)
class DiscordGuildAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "guild_id",
        "is_primary",
        "is_active",
        "last_seen_at",
        "updated_at",
    )
    list_filter = ("is_primary", "is_active")
    search_fields = ("name", "guild_id")
    readonly_fields = (
        "guild_id",
        "name",
        "is_primary",
        "is_active",
        "last_seen_at",
        "created_at",
        "updated_at",
    )
    actions = ("sync_guilds",)

    def has_add_permission(self, request):
        return False

    @admin.action(description="Sync guilds from Discord")
    def sync_guilds(self, request, queryset):
        del queryset
        try:
            count = sync_discord_guilds()
        except Exception as error:
            self.message_user(
                request,
                f"Failed to sync Discord guilds: {error}",
                level=messages.ERROR,
            )
            return
        self.message_user(
            request,
            f"Synced {count} guild(s) from Discord.",
            level=messages.SUCCESS,
        )


@admin.register(DiscordChannel)
class DiscordChannelAdmin(admin.ModelAdmin):
    form = DiscordChannelAdminForm
    list_display = (
        "name",
        "guild",
        "channel_type",
        "track_voice_activity",
        "hide_from_fleets",
        "receive_capital_pings",
        "receive_amarr_fleet_pings",
        "receive_lp_buyback",
        "receive_buyback",
        "receive_lp_conversion_alerts",
        "receive_recruiter_alerts",
        "channel_id",
        "updated_at",
    )
    list_filter = (
        "guild",
        "channel_type",
        "track_voice_activity",
        "hide_from_fleets",
        "receive_capital_pings",
        "receive_amarr_fleet_pings",
        "receive_lp_buyback",
        "receive_buyback",
        "receive_lp_conversion_alerts",
        "receive_recruiter_alerts",
    )
    search_fields = ("name", "channel_id", "guild__name")
    readonly_fields = (
        "channel_id",
        "name",
        "channel_type",
        "created_at",
        "updated_at",
    )

    def get_fields(self, request, obj=None):
        if obj:
            return (
                "guild",
                "channel_id",
                "name",
                "channel_type",
                "track_voice_activity",
                "hide_from_fleets",
                "receive_capital_pings",
                "receive_amarr_fleet_pings",
                "receive_lp_buyback",
                "receive_buyback",
                "receive_lp_conversion_alerts",
                "receive_recruiter_alerts",
                "created_at",
                "updated_at",
            )
        return (
            "discord_channel_pick",
            "track_voice_activity",
            "hide_from_fleets",
            "receive_capital_pings",
            "receive_amarr_fleet_pings",
            "receive_lp_buyback",
            "receive_buyback",
            "receive_lp_conversion_alerts",
            "receive_recruiter_alerts",
        )

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if (
            not change
            and not DiscordGuild.objects.filter(is_active=True).exists()
        ):
            messages.warning(
                request,
                "No active Discord guilds are synced yet. Run “Sync guilds from Discord”.",
            )


class AllianceSubscriptionForm(forms.ModelForm):
    """The alliance's own schedule and ping channels."""

    purpose = forms.ChoiceField(
        choices=[
            (purpose.value, purpose.label)
            for purpose in (
                DiscordChannelSubscription.Purpose.SCHEDULE,
                DiscordChannelSubscription.Purpose.FLEET_PINGS,
            )
        ]
    )

    class Meta:
        model = DiscordChannelSubscription
        fields = ("channel", "purpose", "campaign", "tribe_group")

    def clean_channel(self):
        channel = self.cleaned_data["channel"]
        if channel.guild.guild_id != int(settings.DISCORD_GUILD_ID or 0):
            raise forms.ValidationError(
                "Only channels on the alliance server."
            )
        return channel

    def clean(self):
        cleaned = super().clean()
        self.instance.owner = DiscordChannelSubscription.Owner.ALLIANCE
        return cleaned


@admin.register(DiscordChannelSubscription)
class DiscordChannelSubscriptionAdmin(admin.ModelAdmin):
    """Alliance registrations only; corporations and campaigns manage
    theirs on the site."""

    form = AllianceSubscriptionForm
    list_display = (
        "channel",
        "purpose",
        "campaign",
        "tribe_group",
        "registered_by",
        "last_posted_at",
        "last_error",
    )
    list_filter = ("purpose",)

    def get_queryset(self, request):
        return (
            super()
            .get_queryset(request)
            .filter(owner=DiscordChannelSubscription.Owner.ALLIANCE)
        )

    def save_model(self, request, obj, form, change):
        obj.owner = DiscordChannelSubscription.Owner.ALLIANCE
        obj.registered_by = obj.registered_by or request.user
        super().save_model(request, obj, form, change)
        boards.queue_boards((obj.purpose,))

    def delete_model(self, request, obj):
        purpose = obj.purpose
        super().delete_model(request, obj)
        boards.queue_boards((purpose,))

    def delete_queryset(self, request, queryset):
        super().delete_queryset(request, queryset)
        boards.queue_boards(boards.BOARD_PURPOSES)
