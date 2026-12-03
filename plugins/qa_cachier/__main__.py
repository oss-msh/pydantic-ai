import sys

from dotenv import load_dotenv

from core.model import resolve_model
from plugins.qa_cachier import QaCachier

DEFAULT_PROMPT = 'PR은 어디로 보내나요?'


def main() -> None:
    load_dotenv()
    prompt = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_PROMPT
    model = resolve_model()
    plugin = QaCachier(model=model)
    print(f'[System] 플러그인: {plugin.get_name()} | 모델: {model}')
    response = plugin.run(prompt)
    print(f'[Agent] {response}')


if __name__ == '__main__':
    main()
