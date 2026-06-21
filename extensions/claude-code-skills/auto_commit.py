"""
自动 Commit Skill

这个 Skill 让 Claude Code 能够自动管理 Git 版本控制，
定期将工作成果 commit 和 push 到远程仓库。

使用方式:
    1. 在 Claude Code 中使用 /commit 命令
    2. 或者手动调用: python -m extensions.claude_code_skills.auto_commit

配置:
    - COMMIT_INTERVAL: 自动 commit 间隔（秒）
    - AUTO_PUSH: 是否自动 push
"""
import os
import subprocess
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# 项目根目录
PROJECT_ROOT = Path(__file__).parent.parent.parent


def parse_porcelain(output: str) -> List[str]:
    """解析 ``git status --porcelain`` (v1) 的输出。

    Porcelain v1 是定宽格式: 前两个字符是 XY 状态码, 第三个字符是空格,
    其余部分是路径。不能用 ``line.strip()`` 解析, 因为那会破坏前导空格的状态码
    (例如 ``" M file.py"``) 并误伤包含空格的路径。

    对于重命名/复制 (X 为 ``R`` 或 ``C``), 路径形如 ``old -> new``,
    取目标路径 (new)。

    返回规范化后的条目列表, 每个条目为 ``"XY <path>"`` ——
    保留了 2 字符状态码 + 空格 + 正确路径, 以便下游按状态码切片/判断。
    """
    entries: List[str] = []
    for line in output.split("\n"):
        # 仅丢弃整行换行残留; 不要 strip 掉前导的状态码空格。
        if not line or len(line) < 4:
            continue
        xy = line[:2]
        path = line[3:]
        if xy and xy[0] in ("R", "C") and " -> " in path:
            # 重命名/复制: 取目标路径
            path = path.split(" -> ", 1)[1]
        entries.append(f"{xy} {path}")
    return entries


class GitManager:
    """Git 管理器"""

    def __init__(self, repo_path: Path = PROJECT_ROOT):
        self.repo_path = repo_path
        self.branch = self._get_current_branch()

    def _run(self, cmd: List[str], check: bool = True) -> subprocess.CompletedProcess:
        """运行 Git 命令"""
        full_cmd = ["git"] + cmd
        logger.debug(f"Running: {' '.join(full_cmd)}")
        result = subprocess.run(
            full_cmd,
            cwd=self.repo_path,
            capture_output=True,
            text=True,
            check=check
        )
        return result

    def _get_current_branch(self) -> str:
        """获取当前分支"""
        try:
            result = self._run(["rev-parse", "--abbrev-ref", "HEAD"])
            return result.stdout.strip()
        except:
            return "unknown"

    def status(self) -> dict:
        """获取仓库状态"""
        result = self._run(["status", "--porcelain"], check=False)
        # 用定宽 porcelain 解析, 避免 line.strip() 破坏状态码与路径。
        changed_files = parse_porcelain(result.stdout)

        # 按状态码 (XY) 分桶, 而不是 .strip() 后猜测。
        # X (index/staged) 列非空且非 '?'/' ' 表示已暂存。
        untracked = [f for f in changed_files if f.startswith("?? ")]
        staged = [f for f in changed_files if f[:2] not in ("??",) and f[0] not in (" ", "?")]

        return {
            "branch": self.branch,
            "changed_files": len(changed_files),
            "staged": len(staged),
            "untracked": len(untracked),
            "files": changed_files
        }

    def add(self, files: Optional[List[str]] = None) -> bool:
        """添加文件到暂存区"""
        if files is None:
            return self._run(["add", "."]).returncode == 0
        for f in files:
            if self._run(["add", f], check=False).returncode != 0:
                logger.warning(f"Failed to add: {f}")
        return True

    def commit(self, message: str) -> bool:
        """创建 commit"""
        # 添加 Co-Authored-By
        full_message = f"{message}\n\nCo-Authored-By: Claude Opus 4.5 <noreply@anthropic.com>"
        result = self._run(["commit", "-m", full_message], check=False)
        return result.returncode == 0

    def push(self, remote: str = "origin", branch: str = None) -> bool:
        """推送到远程"""
        branch = branch or self.branch
        result = self._run(["push", remote, branch], check=False)
        return result.returncode == 0

    def create_branch(self, branch_name: str) -> bool:
        """创建新分支"""
        result = self._run(["checkout", "-b", branch_name], check=False)
        return result.returncode == 0

    def log(self, n: int = 5) -> List[dict]:
        """获取最近的 commits"""
        result = self._run(["log", "-n", str(n), "--pretty=format:%H|%s|%an|%ad", "--date=iso"])
        commits = []
        for line in result.stdout.strip().split('\n'):
            if line:
                parts = line.split('|')
                if len(parts) >= 4:
                    commits.append({
                        "hash": parts[0],
                        "message": parts[1],
                        "author": parts[2],
                        "date": parts[3]
                    })
        return commits

    def has_remote(self) -> bool:
        """检查是否有远程仓库"""
        result = self._run(["remote", "-v"])
        return "origin" in result.stdout and "fetch" in result.stdout

    def is_dirty(self) -> bool:
        """检查是否有未提交的更改"""
        status = self.status()
        return status["changed_files"] > 0


def generate_commit_message(additions: List[str], modifications: List[str]) -> str:
    """生成 commit message

    遵循 Conventional Commits 规范:
    - feat: 新功能
    - fix: 修复 bug
    - docs: 文档更新
    - test: 测试相关
    - chore: 构建/工具相关
    """
    # 检测主要变更类型
    has_tests = any("test" in f.lower() for f in additions + modifications)
    has_docs = any("docs/" in f or "README" in f or ".md" in f for f in additions + modifications)
    has_docker = any("docker" in f.lower() or "compose" in f.lower() for f in additions + modifications)

    if has_tests:
        prefix = "test"
        summary = "Add real environment tests"
    elif has_docker:
        prefix = "chore"
        summary = "Update Docker test environment"
    elif has_docs:
        prefix = "docs"
        summary = "Update documentation"
    else:
        prefix = "feat"
        summary = "Add new features"

    # 添加具体文件列表
    details = []
    if additions:
        details.append(f"\nAdded:\n  - " + "\n  - ".join(additions[:5]))
    if modifications:
        details.append(f"\nModified:\n  - " + "\n  - ".join(modifications[:5]))

    return f"{prefix}: {summary}" + "".join(details)


def auto_commit(message: str = None, push: bool = False) -> dict:
    """自动 commit

    Args:
        message: commit message，如果为 None 则自动生成
        push: 是否自动 push

    Returns:
        操作结果
    """
    git = GitManager()

    # 检查状态
    status = git.status()
    logger.info(f"Branch: {status['branch']}")
    logger.info(f"Changed files: {status['changed_files']}")

    if not status["files"]:
        return {
            "success": False,
            "message": "No changes to commit"
        }

    # 解析文件
    additions = [f[3:] for f in status["files"] if f.startswith("?? ")]
    modifications = [f[3:] for f in status["files"] if not f.startswith("?? ") and f]

    logger.info(f"New files: {len(additions)}")
    logger.info(f"Modified files: {len(modifications)}")

    # 生成 commit message
    if message is None:
        message = generate_commit_message(additions, modifications)

    logger.info(f"Commit message: {message}")

    # Add files
    git.add()

    # Commit
    if not git.commit(message):
        return {
            "success": False,
            "message": "Commit failed"
        }

    result = {
        "success": True,
        "message": "Changes committed",
        "commit_message": message,
        "branch": git.branch,
        "files": status["files"]
    }

    # Push
    if push and git.has_remote():
        logger.info(f"Pushing to origin/{git.branch}...")
        if git.push():
            result["pushed"] = True
            result["message"] += " and pushed"
        else:
            result["pushed"] = False
            result["message"] += " (push failed)"

    return result


def main():
    """命令行入口"""
    import argparse

    parser = argparse.ArgumentParser(description="Auto commit tool")
    parser.add_argument("-m", "--message", help="Commit message")
    parser.add_argument("-p", "--push", action="store_true", help="Push to remote")
    parser.add_argument("-s", "--status", action="store_true", help="Show status only")
    parser.add_argument("-l", "--log", action="store_true", help="Show recent commits")

    args = parser.parse_args()

    git = GitManager()

    if args.status:
        status = git.status()
        print(f"Branch: {status['branch']}")
        print(f"Changed files: {status['changed_files']}")
        for f in status["files"]:
            print(f"  {f}")
    elif args.log:
        commits = git.log(10)
        print(f"Recent commits on '{git.branch}':")
        for c in commits:
            print(f"  {c['hash'][:8]} - {c['message']} ({c['date']})")
    else:
        result = auto_commit(args.message, args.push)
        if result["success"]:
            print(f"✓ {result['message']}")
        else:
            print(f"✗ {result['message']}")


if __name__ == "__main__":
    main()
