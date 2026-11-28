#!/usr/bin/env python3
"""File a Baker Street report: archive it on the pull request's evidence branch, then update its role's comment."""
import sys

COMMENT_LIMIT = 65536
COMMENT_ROLES = ('holmes', 'watson', 'moriarty', 'report')
ARCHIVE_ROLES = ('checker', 'blind_pass', 'case')


def redact(text, home):
    raise NotImplementedError


def scan(text):
    raise NotImplementedError


def archive_path(round_, role, label=None):
    raise NotImplementedError


def marker(role, pr):
    raise NotImplementedError


def parse_changelog(body):
    raise NotImplementedError


def render_comment(role, repo, pr, tldr, report, report_url, earlier, rows, row):
    raise NotImplementedError


def main(argv=None):
    raise NotImplementedError


if __name__ == '__main__':
    sys.exit(main())
