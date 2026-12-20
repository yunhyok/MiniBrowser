"""Local Codex projects use the native conversation and review widgets."""
from antigravity_tab import AntigravityTab
from antigravity_tab import project_file as agy_project_file
from codex_client import CodexClient
from codex_transport import find_codex


def project_file():
    return agy_project_file().with_name("codex-projects.json")


class CodexTab(AntigravityTab):
    provider = "Codex"
    glyph = "codex"
    shortcut = "Ctrl+Shift+K"

    def __init__(self, parent=None, *, state_path=None, client_factory=CodexClient):
        super().__init__(parent, state_path=state_path or project_file(), client_factory=client_factory)

    def cli_path(self):
        return find_codex()

    def permission_note(self, folder):
        return "처음에는 읽기 전용입니다. 폴더 편집을 켜면 일부 변경이 승인 없이 저장될 수 있습니다. "

    def cli_help(self):
        return [
            ("Codex CLI", find_codex() or "공식 Codex CLI를 설치한 후 다시 시도하세요. Windows용 Codex 앱과 VS Code용 공식 확장도 확인합니다."),
            ("로그인과 연결", ("PowerShell에서 codex login으로 로그인하세요. 프로젝트를 열면 로컬 Codex 앱 서버가 시작됩니다. "
             "웹 탭에서 ChatGPT에 로그인해도 CLI에는 별도로 로그인이 필요할 수 있습니다.")),
            ("읽기 전용과 폴더 편집", ("처음에는 Codex의 파일 쓰기를 차단합니다. 작업 모드에서 폴더 편집을 선택하면 프로젝트 안에서 "
             "파일 생성·수정·삭제와 명령 실행이 가능합니다. 승인을 요청하면 파일이나 명령 내용을 확인한 뒤 결정하세요.")),
            ("대화 기록과 변경", ("같은 폴더의 Codex 대화를 다시 열거나 분기할 수 있습니다. 대화당 최근 요청 40건까지 표시합니다. "
             "다른 앱에서 진행 중인 작업을 마친 후 여세요. 대화가 달라도 같은 프로젝트의 파일을 공유합니다.")),
            ("파일과 첨부", "텍스트와 이미지를 첨부할 수 있습니다. 파일 탭에서 직접 편집하고 저장하는 기능은 Codex의 작업 모드와 무관합니다."),
        ]
