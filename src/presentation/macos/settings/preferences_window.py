"""좌측 기능 탐색과 우측 편집을 분리한 네이티브 설정 창이다."""

from collections.abc import Callable
from dataclasses import replace
from typing import Literal

from AppKit import (
    NSApplication,
    NSBox,
    NSBoxCustom,
    NSButton,
    NSColor,
    NSNoBorder,
    NSNoTitle,
    NSPopUpButton,
    NSScreen,
    NSScrollView,
    NSView,
    NSVisualEffectBlendingModeBehindWindow,
    NSVisualEffectMaterialSidebar,
    NSVisualEffectStateFollowsWindowActiveState,
    NSVisualEffectView,
    NSWindowCollectionBehaviorFullScreenAuxiliary,
    NSWindowCollectionBehaviorMoveToActiveSpace,
)
from Foundation import NSNotification, NSObject

from src.application.credentials import CredentialError, CredentialSecret, validated_secret
from src.application.data_backup import DataBackupActions
from src.application.notifications import NotificationChannel
from src.application.notion_people import NotionPeople
from src.application.notion_watch_desktop import WatchClient
from src.application.settings.work_rules_settings import WorkRulesDocument
from src.domain.preferences import (
    DEPARTURE_DISPLAYS,
)
from src.presentation.macos.design_system.cards import (
    card_height,
    form_control_y,
    form_row_y,
    row_label,
    settings_card,
)
from src.presentation.macos.design_system.controls import button, label
from src.presentation.macos.design_system.tokens import CARD_PADDING, FORM_CONTROL_X
from src.presentation.macos.glass_panel import auxiliary_window
from src.presentation.macos.settings.app_info_view import AppInfoView
from src.presentation.macos.settings.data_backup_view import DataBackupView
from src.presentation.macos.settings.mcp_settings_controller import McpSettingsController
from src.presentation.macos.settings.mcp_settings_view import McpSettingsView
from src.presentation.macos.settings.notification_check_view import NotificationCheckView
from src.presentation.macos.settings.notification_identity_controller import (
    NotificationIdentityController,
)
from src.presentation.macos.settings.notification_preferences import NotificationPreferences
from src.presentation.macos.settings.notion_credentials_controller import (
    NotionCredentialsController,
)
from src.presentation.macos.settings.notion_credentials_view import NotionCredentialsView
from src.presentation.macos.settings.notion_token_capture import (
    CONNECTION_TOKEN_URL,
    PERSONAL_TOKEN_URL,
    NotionTokenCapture,
)
from src.presentation.macos.settings.preferences_controller import PreferencesController
from src.presentation.macos.settings.preferences_sidebar import PreferencesSidebar, SettingsPage
from src.presentation.macos.settings.runtime_settings_controller import RuntimeSettingsController
from src.presentation.macos.settings.runtime_settings_form import RuntimeSettingsForm
from src.presentation.macos.settings.slack_settings_controller import SlackSettingsController
from src.presentation.macos.settings.slack_settings_view import SlackSettingsView
from src.presentation.macos.settings.watch_settings_view import WatchSettingsView
from src.presentation.macos.settings.work_rules_form import WorkRulesEditor, WorkRulesForm
from src.presentation.macos.update_button import UpdateChecks
from src.presentation.macos.utils.layout import frame, place_label


class PreferencesActions(NSObject):
    """설정 창의 네이티브 입력을 화면 상태로 연결한다."""

    owner: "PreferencesWindow"

    def changed_(self, sender: object) -> None:
        """선택 변경을 자동 저장 초안으로 전달한다."""
        self.owner.changed()

    def workCardVisibility_(self, sender: NSButton) -> None:
        """근무 카드 표시 선택을 자동 저장한다."""
        value = self.owner.controller.value
        if value is not None:
            self.owner.controller.change(replace(value, show_work_card=bool(sender.state())))
            self.owner.render()

    def departureDisplay_(self, sender: object) -> None:
        """근무 카드의 퇴근 표시 방식을 자동 저장 초안으로 전달한다."""
        self.owner.change_departure_display()

    def windowWillClose_(self, notification: NSNotification) -> None:
        """기본 닫기 버튼과 단축키 모두에서 임시 인증 표시를 지운다."""
        self.owner.clear_private_fields()

    def reload_(self, sender: object) -> None:
        """확정 설정을 다시 읽어 충돌·연결 실패를 복구한다."""
        if (
            self.owner._selected_page == SettingsPage.WORK_RULES
            and self.owner._work_rules is not None
        ):
            self.owner._work_rules.reload()
        elif (
            self.owner._selected_page == SettingsPage.SLACK
            and self.owner._slack_controller is not None
        ):
            self.owner._slack_controller.reload(allow_prompt=True)
        elif (
            self.owner._selected_page == SettingsPage.MCP and self.owner._mcp_controller is not None
        ):
            self.owner._mcp_controller.reload()
        elif (
            self.owner._selected_page == SettingsPage.NOTION
            and self.owner._runtime_controller is not None
        ):
            self.owner._runtime_controller.reload()
        else:
            self.owner.controller.reload()
        if (
            self.owner._selected_page == SettingsPage.NOTION
            and self.owner._credentials_controller is not None
        ):
            self.owner._credentials_controller.reload(allow_prompt=True)
        self.owner.render()

    def runtimeEdited_(self, sender: object) -> None:
        """입력은 즉시 저장하지 않고 초안 변경으로 표시한다."""
        if self.owner._runtime_form is not None:
            self.owner._runtime_form.mark_edited()
        self.owner.render()

    def controlTextDidChange_(self, notification: NSNotification) -> None:
        """문자 입력도 페이지 이동 전에 초안 상태로 남긴다."""
        if (
            self.owner._credentials_view is not None
            and notification.object() == self.owner._credentials_view.token
        ):
            self.owner._credentials_controller_input()
        else:
            self.runtimeEdited_(notification)

    def saveRuntime_(self, sender: object) -> None:
        """검증된 폼을 명시적으로 저장한다."""
        if self.owner._selected_page == SettingsPage.WORK_RULES:
            self.owner.save_work_rules()
        else:
            self.owner.save_runtime()

    def restartRuntime_(self, sender: object) -> None:
        """저장 완료 뒤 관리 서비스로 다시 시작한다."""
        if (
            self.owner._selected_page == SettingsPage.WORK_RULES
            and self.owner._work_rules is not None
        ):
            if not self.owner._other_edits_pending():
                self.owner._work_rules.restart()
        elif self.owner._runtime_controller is not None and not self.owner._restart_edits_pending():
            credentials = self.owner._credentials_controller
            self.owner._runtime_controller.restart(
                provider_pending=bool(credentials and credentials.restart_required)
            )
        self.owner.render()

    def saveCredential_(self, sender: object) -> None:
        """새 토큰은 확인 후 한 번 저장한다."""
        self.owner.perform_credential("save")

    def checkCredential_(self, sender: object) -> None:
        """현재 저장된 토큰만 확인한다."""
        self.owner.perform_credential("check")

    def createPersonalToken_(self, sender: object) -> None:
        """개인 토큰 페이지를 열고 복사를 기다린다."""
        self.owner.start_token_capture(PERSONAL_TOKEN_URL)

    def createConnectionToken_(self, sender: object) -> None:
        """개인 토큰이 막힌 워크스페이스는 통합 연결 페이지를 열고 복사를 기다린다."""
        self.owner.start_token_capture(CONNECTION_TOKEN_URL)

    def personChosen_(self, sender: object) -> None:
        """사용자 메뉴에서 고른 사람을 본인 ID 초안으로 쓴다."""
        if self.owner._runtime_form is not None:
            self.owner._runtime_form.choose_person()
        self.owner.render()

    def cancelTokenCapture_(self, sender: object) -> None:
        """토큰 복사 감지를 멈춘다."""
        self.owner.cancel_token_capture()

    def deleteCredential_(self, sender: object) -> None:
        """인증 카드의 명시적 삭제를 전달한다."""
        self.owner.perform_credential("delete")


class PreferencesWindow:
    """기능별 페이지를 전환하면서 입력·스크롤·자동 저장을 보존한다."""

    def __init__(
        self,
        controller: PreferencesController,
        channels: tuple[NotificationChannel, ...],
        runtime_controller: RuntimeSettingsController | None = None,
        credentials_controller: NotionCredentialsController | None = None,
        mcp_controller: McpSettingsController | None = None,
        identity_controller: NotificationIdentityController | None = None,
        slack_controller: SlackSettingsController | None = None,
        work_rules: WorkRulesEditor | None = None,
        pending_work_edits: Callable[[], bool] | None = None,
        watch_client: WatchClient | None = None,
        data_backup: DataBackupActions | None = None,
        app_updates: UpdateChecks | None = None,
        open_url: Callable[[str], None] | None = None,
        notion_people: Callable[[], NotionPeople] | None = None,
    ) -> None:
        """설정 작업자와 설치된 채널만 주입받는다."""
        self._render_state: object = None
        self._open_url = open_url
        self._token_capture = NotionTokenCapture()
        # 토큰 저장 요청이 진행 중인지와, 성공하면 자동으로 다시 시작할지(처음 등록·만료 교체)다.
        self._token_saving = False
        self._restart_after_token = False
        self._pending_work_edits = pending_work_edits
        self._backup_view: DataBackupView | None = None
        self._work_rules = work_rules
        self._work_rules_form: WorkRulesForm | None = None
        self._slack_controller = slack_controller
        self._slack_view: SlackSettingsView | None = None
        self._selected_page = SettingsPage.SCREEN
        self.controller = controller
        self._runtime_controller = runtime_controller
        self._credentials_controller = credentials_controller
        self._mcp_controller = mcp_controller
        self._identity_controller = identity_controller
        self._identity_view: NotificationCheckView | None = None
        self._mcp_view: McpSettingsView | None = None
        self._credentials_view: NotionCredentialsView | None = None
        self._runtime_form: RuntimeSettingsForm | None = None
        self._actions = PreferencesActions.alloc().init()
        self._actions.owner = self
        screen = NSScreen.mainScreen()
        height = min(600.0, max(500.0, screen.visibleFrame()[1][1] - 60)) if screen else 600.0
        self._window = auxiliary_window("Catch 설정", 760, height)
        self._window.setCollectionBehavior_(
            NSWindowCollectionBehaviorMoveToActiveSpace
            | NSWindowCollectionBehaviorFullScreenAuxiliary
        )
        self._window.setDelegate_(self._actions)
        content = NSView.alloc().initWithFrame_(frame(0, 0, 760, height))
        # 시스템 설정처럼 사이드바만 바탕화면이 비치는 재질로 두고 본문은 불투명한 창 배경을 쓴다.
        sidebar = NSVisualEffectView.alloc().initWithFrame_(frame(0, 0, 148, height))
        sidebar.setMaterial_(NSVisualEffectMaterialSidebar)
        sidebar.setBlendingMode_(NSVisualEffectBlendingModeBehindWindow)
        sidebar.setState_(NSVisualEffectStateFollowsWindowActiveState)
        content.addSubview_(sidebar)
        # 창 뒤가 비치려면 창 자체는 투명해야 하므로 본문 영역에만 불투명 배경을 깐다.
        body = NSBox.alloc().initWithFrame_(frame(148, 0, 760 - 148, height))
        body.setBoxType_(NSBoxCustom)
        body.setBorderType_(NSNoBorder)
        body.setTitlePosition_(NSNoTitle)
        body.setCornerRadius_(0)
        body.setFillColor_(NSColor.windowBackgroundColor())
        content.addSubview_(body)
        self._window.setContentView_(content)
        label(content, "설정", 82, height - 44, 60, size=17, bold=True)
        self._page_title = label(
            content, SettingsPage.SCREEN.title, 188, height - 44, 450, size=17, bold=True
        )
        viewport = height - 102
        pages: tuple[SettingsPage, ...] = (SettingsPage.SCREEN, SettingsPage.NOTIFICATIONS)
        if runtime_controller is not None:
            pages += (SettingsPage.NOTION,)
        if mcp_controller is not None:
            pages += (SettingsPage.MCP,)
        if slack_controller is not None:
            pages += (SettingsPage.SLACK,)
        if work_rules is not None:
            pages += (SettingsPage.WORK_RULES,)
        if watch_client is not None and open_url is not None:
            pages += (SettingsPage.WATCH,)
        if data_backup is not None:
            pages += (SettingsPage.BACKUP,)
        pages += (SettingsPage.ABOUT,)
        self._pages = {
            page: self._page(content, viewport) for page in pages if page != SettingsPage.WATCH
        }
        # 버전과 업데이트 확인은 사이드바 아래 대신 앱 정보 페이지에 모은다.
        AppInfoView(self._pages[SettingsPage.ABOUT], viewport, app_updates)
        if data_backup is not None:
            self._backup_view = DataBackupView(
                self._pages[SettingsPage.BACKUP], viewport, data_backup, self._restart_edits_pending
            )
        self.watch_view = (
            WatchSettingsView(content, viewport, watch_client, open_url)
            if watch_client is not None and open_url is not None
            else None
        )
        self._build_screen_page(self._pages[SettingsPage.SCREEN], viewport)
        self._build_notification_page(self._pages[SettingsPage.NOTIFICATIONS], viewport, channels)
        if runtime_controller is not None:
            self._runtime_form = RuntimeSettingsForm(
                self._pages[SettingsPage.NOTION],
                viewport,
                runtime_controller,
                self._actions,
                notion_people,
            )
        if credentials_controller is not None:
            page = self._pages.get(SettingsPage.NOTION)
            document = page.documentView() if page else None
            if document is not None:
                self._credentials_view = NotionCredentialsView(
                    document, credentials_controller, self._actions
                )
        if mcp_controller is not None:
            self._mcp_view = McpSettingsView(
                self._pages[SettingsPage.MCP], viewport, mcp_controller
            )
        if slack_controller is not None:
            self._slack_view = SlackSettingsView(
                self._pages[SettingsPage.SLACK], viewport, slack_controller
            )
        if work_rules is not None:
            self._work_rules_form = WorkRulesForm(
                self._pages[SettingsPage.WORK_RULES], viewport, work_rules
            )
        self._status = label(content, "설정 불러오는 중…", 188, 22, 402, size=12, secondary=True)
        self._reload = button(content, "다시 불러오기", 624, 18.5, 110, self._actions, "reload:")
        self._runtime_save = button(content, "저장", 556, 18.5, 80, self._actions, "saveRuntime:")
        self._runtime_restart = button(
            content, "다시 시작", 644, 18.5, 90, self._actions, "restartRuntime:"
        )
        self._sidebar = PreferencesSidebar(content, height, self._show_page, pages=pages)
        self._show_page(SettingsPage.SCREEN)
        self.render()

    def _page(self, parent: NSView, height: float) -> NSScrollView:
        """각 기능의 스크롤 위치를 별도 뷰에서 보존한다."""
        view = NSScrollView.alloc().initWithFrame_(frame(160, 50, 584, height))
        view.setHasVerticalScroller_(True)
        view.setAutohidesScrollers_(True)
        view.setDrawsBackground_(False)
        view.setBorderType_(NSNoBorder)
        parent.addSubview_(view)
        return view

    def _build_screen_page(self, page: NSScrollView, viewport: float) -> None:
        """메뉴바 근무 카드의 퇴근 표시 방식을 설정한다."""
        height = max(284.0, viewport)
        document = NSView.alloc().initWithFrame_(frame(0, 0, 584, height))
        page.setDocumentView_(document)
        work_card = settings_card(document, "근무 카드", 2, top=height - CARD_PADDING)
        row = form_row_y(card_height(2), 0)
        self._show_work_card = NSButton.checkboxWithTitle_target_action_(
            "메뉴바에 근무 카드 표시", self._actions, "workCardVisibility:"
        )
        self._show_work_card.setFrame_(frame(FORM_CONTROL_X, form_control_y(row, 24), 220, 24))
        work_card.addSubview_(self._show_work_card)
        row = form_row_y(card_height(2), 1)
        row_label(work_card, "퇴근 표시", row)
        self._departure_display = NSPopUpButton.alloc().initWithFrame_pullsDown_(
            frame(FORM_CONTROL_X - 3, form_control_y(row, 26), 160, 26), False
        )
        self._departure_display.addItemsWithTitles_(["퇴근 시각", "남은 시간"])
        self._departure_display.setTarget_(self._actions)
        self._departure_display.setAction_("departureDisplay:")
        work_card.addSubview_(self._departure_display)
        document.scrollPoint_((0, max(0, height - viewport)))

    def _build_notification_page(
        self, page: NSScrollView, viewport: float, channels: tuple[NotificationChannel, ...]
    ) -> None:
        """알림 사용·채널·종류를 구분하고 카드 안쪽 시작점을 맞춘다."""
        controls = self._notification_view = NotificationPreferences(
            page,
            viewport,
            channels,
            self._actions,
            self.apply_departure_offsets,
            self.change_inbox_fields,
            permission=self._identity_controller is not None,
        )
        if self._identity_controller is not None and controls.permission_row is not None:
            parent, row_y = controls.permission_row
            self._identity_view = NotificationCheckView(parent, row_y, self._identity_controller)
        self._enabled = controls.enabled
        self._channels = controls.channels

    def _show_page(self, selected: SettingsPage) -> None:
        """선택한 기능만 보여주고 다른 페이지의 입력 상태는 유지한다."""
        connections = selected == SettingsPage.WATCH
        if selected not in self._pages and (not connections or self.watch_view is None):
            return
        slack = self._slack_controller
        if (
            selected == SettingsPage.SLACK
            and slack is not None
            and not (slack.busy or slack.member_dirty or slack.token_dirty or slack.app_dirty)
        ):
            slack.reload()
        if self.watch_view is not None:
            if connections:
                self.watch_view.show("pages")
            else:
                self.watch_view.root.setHidden_(True)
        self._selected_page = selected
        self._page_title.setStringValue_(selected.title)
        for page, view in self._pages.items():
            view.setHidden_(page != selected)
        runtime_page = selected in (
            SettingsPage.NOTION,
            SettingsPage.WORK_RULES,
        )
        self._runtime_save.setHidden_(not runtime_page)
        self._runtime_restart.setHidden_(not runtime_page)
        # 백업·앱 정보에는 다시 불러올 저장 설정이 없다.
        informational = connections or selected in (
            SettingsPage.BACKUP,
            SettingsPage.ABOUT,
        )
        self._reload.setHidden_(informational)
        self._status.setHidden_(selected == SettingsPage.ABOUT or connections)
        self._reload.setFrame_(frame(438 if runtime_page else 624, 18.5, 110, 26))
        place_label(self._status, 188, 22, 238 if runtime_page else 402, 19)
        self._render_state = None
        self.render()

    def show(self, *, page: SettingsPage | None = None) -> None:
        """일반 열기는 선택을 유지하고, 요청한 페이지가 있으면 그 페이지를 연다."""
        if page is not None and page != self._selected_page:
            self._sidebar.select(page)
        elif self.watch_view is not None and self._selected_page == SettingsPage.WATCH:
            self.watch_view.load()
        self.render()
        NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
        self._window.makeKeyAndOrderFront_(None)

    def change_departure_display(self) -> None:
        """고른 퇴근 표시 방식만 바꾸고 나머지 설정은 그대로 둔다."""
        value = self.controller.value
        index = self._departure_display.indexOfSelectedItem()
        if value is None or not 0 <= index < len(DEPARTURE_DISPLAYS):
            return
        self.controller.change(replace(value, departure_display=DEPARTURE_DISPLAYS[index]))
        self.render()

    def change_inbox_fields(self, fields: tuple[str, ...]) -> None:
        """화면 표시 설정만 바꿔 기존 자동 저장 경로로 보낸다."""
        value = self.controller.value
        if value is not None:
            self.controller.change(replace(value, inbox_fields=fields))
            self.render()

    def apply_departure_offsets(self) -> None:
        """설정된 다른 구독을 보존하고 퇴근 시각만 바꾼다."""
        value = self.controller.value
        if value is None:
            return
        try:
            offsets = self._notification_view.read_offsets()
        except ValueError as error:
            self._status.setStringValue_(str(error))
            return
        other = tuple(key for key in value.notification_types if not key.startswith("departure_"))
        self.controller.change(
            replace(
                value, notification_types=(*other, *(f"departure_{minutes}" for minutes in offsets))
            )
        )
        self.render()

    def changed(self) -> None:
        """표시와 알림 선택을 한 설정 버전의 초안으로 모은다."""
        value = self.controller.value
        if value is None:
            return
        self.controller.change(
            replace(
                value,
                notifications_enabled=self._enabled.state() == 1,
                channels=tuple(
                    key for key, control in self._channels.items() if control.state() == 1
                ),
            )
        )
        self.render()

    def _credentials_controller_input(self) -> None:
        """보안 입력 변경을 일반 계정 폼의 수정으로 오해하지 않는다."""
        if self._credentials_controller is not None and self._credentials_view is not None:
            self._credentials_controller.edited(bool(self._credentials_view.token.stringValue()))
        self.render()

    def perform_credential(self, action: Literal["check", "save", "delete"]) -> None:
        """보안 입력을 저장 요청에서만 읽고 값이 없는 상태로 유지한다."""
        controller = self._credentials_controller
        view = self._credentials_view
        if controller is None or view is None:
            return
        try:
            token = validated_secret(view.token.stringValue()) if action == "save" else None
            if token is not None:
                self._submit_token(token)
            else:
                controller.perform(action, token)
        except CredentialError:
            controller.error_code, controller.error = "invalid", "토큰 형식을 확인하세요."
        self.render()

    def start_token_capture(self, url: str = PERSONAL_TOKEN_URL) -> None:
        """토큰 페이지를 열고 이후 새로 복사한 토큰을 자동으로 확인·저장한다."""
        if self._credentials_controller is None or self._open_url is None:
            return
        self._token_capture.start()
        self._open_url(url)
        self.render()

    def cancel_token_capture(self) -> None:
        """토큰 복사 감지만 멈추고 입력·저장 상태는 그대로 둔다."""
        self._token_capture.stop()
        self.render()

    def _submit_token(self, token: CredentialSecret) -> None:
        """저장 전 상태로 처음 등록·만료 교체인지 판단하고 확인 후 저장을 요청한다."""
        controller = self._credentials_controller
        if controller is None:
            return
        state = controller.state
        self._restart_after_token = (
            state is None
            or not state.configured
            or state.verification == "failed"
            or controller.error_code == "unauthorized"
        )
        controller.perform("save", token)
        self._token_saving = controller.busy

    def _watch_token(self) -> None:
        """감지한 토큰을 저장하고, 실패하면 다음 복사를 기다리고, 성공하면 다시 시작한다."""
        controller = self._credentials_controller
        capture = self._token_capture
        if controller is None:
            return
        if self._token_saving and not controller.busy:
            self._token_saving = False
            if controller.error is None:
                capture.clear_captured()
                capture.stop()
                self._restart_for_token()
                self._refresh_account()
            else:
                capture.resume()
        # 저장할 수 없는 동안 읽으면 복사한 토큰을 놓치므로 편집 가능할 때만 확인한다.
        if controller.editable and not controller.input_dirty:
            token = capture.poll()
            if token is not None:
                self._submit_token(token)
                if not self._token_saving:
                    capture.resume()
        if self._credentials_view is not None:
            self._credentials_view.capturing = capture.active

    def _refresh_account(self) -> None:
        """새 토큰의 사람 목록과 서버가 채운 본인 ID를 다시 읽는다. 편집 중인 초안은 두고 넘어간다."""
        if self._runtime_form is not None:
            self._runtime_form.forget_people()
        runtime = self._runtime_controller
        if runtime is not None and not runtime.dirty:
            runtime.reload()

    def _restart_for_token(self) -> None:
        """처음 등록·만료 교체만 다른 편집이 없을 때 자동으로 적용하고 평소 변경은 버튼을 기다린다."""
        controller = self._credentials_controller
        runtime = self._runtime_controller
        restart, self._restart_after_token = self._restart_after_token, False
        if (
            restart
            and controller is not None
            and controller.restart_required
            and runtime is not None
            and not self._other_edits_pending()
            and not self._restart_edits_pending()
        ):
            runtime.restart(provider_pending=True)

    def save_runtime(self) -> None:
        """입력 오류는 폼에 남기고 검증된 값만 저장 작업자에게 전달한다."""
        if self._runtime_form is not None and self._runtime_controller is not None:
            try:
                self._runtime_controller.save(self._runtime_form.draft())
            except ValueError as error:
                self._runtime_controller.error = str(error)
            self.render()

    def _render_runtime(self) -> None:
        """저장·다시 읽기·재시작 상태를 일반 폼의 푸터에 표시한다."""
        controller = self._runtime_controller
        if controller is None or self._runtime_form is None:
            return
        credentials = self._credentials_controller
        # 토큰이 있을 때만 사람 목록을 읽어 사용자 칸을 이름 메뉴로 바꾼다.
        if credentials is not None and credentials.state and credentials.state.configured:
            self._runtime_form.load_people()
        self._runtime_form.render()
        if self._credentials_view is not None:
            self._credentials_view.render()

        credentials_busy = credentials is not None and credentials.busy
        provider_pending = credentials is not None and credentials.restart_required
        message = controller.message
        if provider_pending and not (controller.dirty or controller.busy or controller.restarting):
            message = "저장됨, 다시 시작 후 적용"
        self._status.setStringValue_(message)
        self._status.setToolTip_(message)

        # 같은 푸터를 쓰는 세 카드의 요청 상태를 모은 뒤 버튼 상태를 한 번만 적용한다.
        self._reload.setEnabled_(not (controller.busy or controller.restarting or credentials_busy))
        self._runtime_save.setEnabled_(
            controller.editable and controller.dirty and not credentials_busy
        )
        self._runtime_restart.setEnabled_(
            controller.editable
            and not controller.dirty
            and not credentials_busy
            and not (credentials and credentials.input_dirty)
            and not self._restart_edits_pending()
            and (controller.can_restart or provider_pending)
        )

    def save_work_rules(self) -> None:
        """입력값이 유효할 때만 읽은 버전의 문서를 저장한다."""
        controller, form = self._work_rules, self._work_rules_form
        if controller is None or form is None or controller.state is None:
            return
        try:
            rules = form.draft()
        except ValueError as error:
            controller.error = str(error)
        else:
            controller.save(WorkRulesDocument(controller.state.settings.revision, rules))
        self.render()

    def _other_edits_pending(self) -> bool:
        """다른 화면의 저장 작업이나 미저장 입력을 재시작으로 잃지 않게 한다."""
        if self._pending_work_edits and self._pending_work_edits():
            return True
        settings = (
            self.controller,
            self._identity_controller,
            self._runtime_controller,
            self._credentials_controller,
            self._slack_controller,
            self._mcp_controller,
        )
        if any(controller is not None and controller.busy for controller in settings):
            return True
        return self._settings_drafts_pending()

    def _settings_drafts_pending(self) -> bool:
        """조회 진행과 별개로 화면에 남은 입력과 재시작을 보호한다."""
        runtime = self._runtime_controller
        credentials = self._credentials_controller
        slack = self._slack_controller
        return bool(
            self.controller.dirty
            or (runtime and (runtime.dirty or runtime.restarting))
            or (credentials and credentials.input_dirty)
            or (slack and (slack.member_dirty or slack.token_dirty or slack.app_dirty))
            or (self._mcp_view and self._mcp_view.is_editing)
        )

    def update_pending(self) -> bool:
        """복원이나 편집 도중에 업데이트 설치가 앱을 종료하지 않게 한다."""
        rules = self._work_rules
        credentials = self._credentials_controller
        slack = self._slack_controller
        # 단순 설정 조회는 중단해도 다음 실행에서 다시 읽을 수 있다.
        return bool(
            (self._pending_work_edits and self._pending_work_edits())
            or self._settings_drafts_pending()
            or (self.controller.busy and not self.controller.loading)
            or (self._identity_controller and self._identity_controller.busy)
            or (self._runtime_controller and self._runtime_controller.saving)
            or (rules and (rules.dirty or rules.saving or rules.restarting))
            or (credentials and credentials.busy and credentials.operation != "read")
            or (slack and slack.busy and slack.operation != "read")
            or (self._mcp_controller and self._mcp_controller.writing)
            or (self.watch_view and self.watch_view.update_pending)
            or (self._backup_view and self._backup_view.busy)
        )

    def _restart_edits_pending(self) -> bool:
        """설정 적용·복원·업데이트 전에 모든 화면의 초안과 저장 작업을 확인한다."""
        rules = self._work_rules
        return self._other_edits_pending() or bool(
            rules and (rules.busy or rules.dirty or rules.restarting)
        )

    def _render_work_rules(self, controller: WorkRulesEditor) -> None:
        """공통 하단 버튼과 상태를 현재 근무 규칙 편집에 연결한다."""
        if self._work_rules_form is not None:
            self._work_rules_form.render()
        blocked = controller.can_restart and self._other_edits_pending()
        message = "다른 변경을 저장하거나 취소하세요." if blocked else controller.message
        self._status.setStringValue_(message)
        self._status.setToolTip_(message)
        self._runtime_save.setEnabled_(controller.editable and controller.dirty)
        self._runtime_restart.setEnabled_(controller.can_restart and not blocked)
        self._reload.setEnabled_(not controller.busy and not controller.restarting)

    def dispose(self) -> None:
        """앱 종료에서만 작업자 수명을 마친다."""
        if self.watch_view is not None:
            self.watch_view.close()
        if self._backup_view is not None:
            self._backup_view.close()
        self.close()

    def tick(self) -> None:
        """닫힌 창에서는 완료된 작업만 회수하고 화면은 다시 열 때 갱신한다."""
        # 토큰 감지는 브라우저로 넘어가 창이 가려지거나 닫혀도 계속한다.
        self._watch_token()
        visible = self._window.isVisible()
        if self.watch_view is not None:
            self.watch_view.tick(visible and self._selected_page == SettingsPage.WATCH)
        if self._backup_view is not None:
            self._backup_view.tick(visible=visible and self._selected_page == SettingsPage.BACKUP)
        if visible:
            self.render()
            return
        if self._credentials_view is not None:
            self._credentials_view.clear_confirmed_input()

    def render(self) -> None:
        """확정값 대신 최신 입력 초안과 진행 상태를 표시한다."""
        if self._identity_view is not None:
            self._identity_view.render()
        if self._selected_page == SettingsPage.BACKUP and self._backup_view is not None:
            self._status.setStringValue_(self._backup_view.message)
            self._status.setToolTip_(self._backup_view.message or None)
            return
        if self._selected_page == SettingsPage.WORK_RULES and self._work_rules is not None:
            self._render_work_rules(self._work_rules)
            return
        if self._selected_page == SettingsPage.SLACK and self._slack_controller is not None:
            if self._slack_view is not None:
                self._slack_view.render()
            self._status.setStringValue_(self._slack_controller.message)
            self._status.setToolTip_(self._slack_controller.message or None)
            self._reload.setEnabled_(not self._slack_controller.busy)
            return
        if self._selected_page == SettingsPage.MCP and self._mcp_controller is not None:
            if self._mcp_view is not None:
                self._mcp_view.render()
            self._status.setStringValue_(self._mcp_controller.message)
            self._status.setToolTip_(self._mcp_controller.message)
            self._reload.setEnabled_(not self._mcp_controller.busy)
            return
        if self._selected_page == SettingsPage.NOTION:
            self._render_runtime()
            return
        controller = self.controller
        value = controller.value
        identity_message = (
            (self._identity_controller.error or self._identity_controller.message)
            if self._selected_page == SettingsPage.NOTIFICATIONS and self._identity_controller
            else None
        )
        state = (
            value,
            controller.busy,
            controller.dirty,
            controller.error,
            identity_message,
        )
        if state == self._render_state:
            return
        self._render_state = state
        editable = value is not None and controller.error is None and not controller.loading
        self._show_work_card.setEnabled_(editable)
        self._show_work_card.setState_(bool(value and value.show_work_card))
        self._departure_display.setEnabled_(editable and bool(value and value.show_work_card))
        if value is not None:
            self._departure_display.selectItemAtIndex_(
                DEPARTURE_DISPLAYS.index(value.departure_display)
            )
        self._notification_view.inbox_display.render(
            value.inbox_fields if value else (), editable=editable
        )
        self._enabled.setEnabled_(editable)
        for control in (
            *self._channels.values(),
            *self._notification_view.departure_controls,
        ):
            control.setEnabled_(editable and value is not None and value.notifications_enabled)
        if value is not None:
            self._enabled.setState_(int(value.notifications_enabled))
            for key, control in self._channels.items():
                control.setState_(int(key in value.channels))
            self._notification_view.show_offsets(value.departure_offsets)
        self._status.setToolTip_(None)
        self._reload.setEnabled_(not controller.busy)
        self._status.setStringValue_(
            controller.error
            or (
                "불러오는 중…"
                if controller.loading
                else "저장 중…"
                if controller.busy
                else "저장 대기…"
                if controller.dirty
                else "저장됨"
            )
        )
        if (
            self._selected_page == SettingsPage.NOTIFICATIONS
            and self._identity_controller is not None
            and not controller.busy
            and not controller.dirty
        ):
            self._status.setStringValue_(
                self._identity_controller.error or self._identity_controller.message
            )

    def close(self) -> None:
        """앱이 종료될 때도 시스템 닫기 절차를 거친다."""
        self._window.close()

    def clear_private_fields(self) -> None:
        """창이 닫힐 때 도움말과 일회성 비밀 표시를 정리한다."""
        if self._mcp_controller is not None:
            self._mcp_controller.forget_secret()
            if self._mcp_view is not None:
                self._mcp_view.render()
        if self._slack_controller is not None:
            self._slack_controller.forget_token()
            if self._slack_view is not None:
                self._slack_view.render()
