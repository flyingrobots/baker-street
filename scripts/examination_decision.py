"""Account for the limits and checks of a source-only decision."""

from . import build_case
from .examination_process import ExaminationError

COVERAGE = (
    'polling-and-retry', 'saved-evidence', 'identity-and-readiness',
    'cli-and-recovery', 'repository-conventions',
)


def entries(values, label):
    if not isinstance(values, list):
        raise ExaminationError(f'The {label} must be a list.')
    result = {}
    for value in values:
        if (not isinstance(value, dict) or not isinstance(value.get('id'), str)
                or not value['id'].strip() or value['id'] in result):
            raise ExaminationError(f'The {label} requires distinct entry IDs.')
        result[value['id']] = value
    return result


def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def assemble(record, reply):
    """Record the source-only evidence limits and the path back to readiness."""
    matrix = entries(reply['coverage_matrix'], 'coverage matrix')
    if set(matrix) != set(COVERAGE):
        raise ExaminationError('The coverage matrix must account for all five stateful review rows.')
    for row in matrix.values():
        if (row.get('disposition') not in ('NOT_EXERCISED', 'INAPPLICABLE')
                or type(row.get('material')) is not bool or not nonempty(row.get('reason'))
                or (row['material'] and row['disposition'] != 'NOT_EXERCISED')):
            raise ExaminationError('A coverage row claims an exercise or lacks a reason.')
    obligations = entries(reply['obligations'], 'decision obligations')
    if not obligations:
        raise ExaminationError('State the contract that the decision is meant to settle.')
    for obligation in obligations.values():
        if (obligation.get('status') not in ('HOLDS', 'FAILS', 'UNRESOLVED')
                or not nonempty(obligation.get('claim')) or not nonempty(obligation.get('evidence'))):
            raise ExaminationError('A decision obligation lacks an outcome, claim or evidence.')

    investigation = [item['claim'] for item in obligations.values() if item['status'] == 'UNRESOLVED']
    investigation.extend(row['reason'] for row in matrix.values() if row['material'])
    if record['notes']['limitation']:
        investigation.append(record['notes']['limitation'])
    proposed = dict(record, findings=reply['findings'], rulings=reply['rulings'],
                    coverage_matrix=reply['coverage_matrix'], decision='INVESTIGATION_REQUIRED')
    _, blockers = build_case.validate(proposed)
    decision = reply['decision']
    if investigation and decision != 'BLOCKED':
        decision = 'INVESTIGATION_REQUIRED'
    if decision in ('CHANGES_REQUIRED', 'BLOCKED') and not blockers:
        raise ExaminationError('A required repair or disqualifier needs an adverse finding.')
    if (decision == 'READY' and any(item['status'] != 'HOLDS' for item in obligations.values())
            or decision == 'INVESTIGATION_REQUIRED' and not investigation and not blockers):
        raise ExaminationError('The stated verdict does not follow from the obligations.')
    if any(item['status'] == 'FAILS' for item in obligations.values()) and not blockers:
        raise ExaminationError('An adverse decision obligation needs a corresponding finding.')

    proposed.update(decision=decision, path_to_ready=blockers)
    proposed['notes']['obligations'] = reply['obligations']
    proposed['notes']['investigations_needed'] = investigation
    build_case.validate(proposed)
    return proposed


def check_plan(record):
    """Identify the material particulars that the decision checker must address."""
    checks = {'decision', 'publication'}
    for field, prefix in (('findings', 'finding'), ('coverage_matrix', 'coverage'),
                          ('probe_triage', 'probe')):
        checks.update(f'{prefix}/{key}' for key in entries(record[field], field))
    for field, prefix in (('obligations', 'obligation'), ('repair_menu', 'repair')):
        checks.update(f'{prefix}/{key}' for key in entries(record['notes'].get(field, []), field))
    return sorted(checks)


def checker_record(response, checks):
    observed = entries(response['checks'], 'decision checks')
    if set(observed) != set(checks):
        raise ExaminationError('The checker did not account for every assigned particular.')
    if any(row.get('result') not in ('HOLDS', 'FAILS', 'UNRESOLVED')
           or not nonempty(row.get('evidence')) for row in observed.values()):
        raise ExaminationError('A decision check lacks a result or its evidentiary basis.')
    return observed
