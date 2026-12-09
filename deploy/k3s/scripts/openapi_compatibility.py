"""요청/응답 방향과 순환 참조를 고려한 OpenAPI 호환성 검사."""
import json


class OpenapiCompatibility:
    DOCUMENTATION = set('summary description externalDocs example examples title deprecated tags'.split())
    MAPS = set('paths components schemas properties patternProperties $defs definitions responses content headers requestBodies securitySchemes callbacks links encoding'.split())
    CONSTRAINTS = set('type format enum const default minimum maximum exclusiveMinimum exclusiveMaximum multipleOf minLength maxLength pattern minItems maxItems uniqueItems minProperties maxProperties additionalProperties unevaluatedProperties allOf anyOf oneOf not nullable readOnly writeOnly discriminator security $ref contains minContains maxContains propertyNames dependentRequired dependentSchemas if then else prefixItems items additionalItems unevaluatedItems'.split())

    def __init__(self, old, new):
        self.old, self.new = old, new
        self.visited, self.errors = set(), []

    def error(self, path, reason):
        self.errors.append('/'.join(str(x) for x in path) + ' — ' + reason)

    def resolve(self, spec, reference):
        if not isinstance(reference, str) or not reference.startswith('#/'):
            return None
        for key in reference[2:].split('/'):
            if not isinstance(spec, dict):
                return None
            spec = spec.get(key.replace('~1', '/').replace('~0', '~'))
        return spec

    def dereference(self, spec, value):
        seen = set()
        while isinstance(value, dict) and '$ref' in value:
            ref = value['$ref']
            if ref in seen:
                return None
            seen.add(ref)
            value = self.resolve(spec, ref)
        return value

    def differences(self):
        self.compare(self.old, self.new, [], 'response')
        return list(dict.fromkeys(self.errors))

    @staticmethod
    def unordered(value):
        if isinstance(value, dict):
            return {k: OpenapiCompatibility.unordered(v) for k, v in sorted(value.items())}
        if isinstance(value, list):
            return sorted((OpenapiCompatibility.unordered(v) for v in value), key=lambda v: json.dumps(v, sort_keys=True))
        return value

    def compare(self, old, fresh, path, direction, map=False):
        if not isinstance(old, dict) or not isinstance(fresh, dict):
            if old != fresh or type(old) is not type(fresh):
                self.error(path, '기존 값 또는 타입 변경')
            return
        if not map and old.get('$ref') and old.get('$ref') == fresh.get('$ref'):
            ref = old['$ref']
            identity = ref, direction
            if identity not in self.visited:
                self.visited.add(identity)
                left, right = self.resolve(self.old, ref), self.resolve(self.new, ref)
                if left is not None and right is not None:
                    self.compare(left, right, path + [ref], direction)
                else:
                    self.error(path, '참조 계약을 확인할 수 없음')
        for key in dict.fromkeys([*old, *fresh]):
            child = path + [key]
            if not map and (key in self.DOCUMENTATION or not path and key == 'info'):
                continue
            if path == ['components'] and key == 'examples':
                continue
            if map:
                if key not in fresh:
                    self.error(child, '기존 필드·경로 삭제')
                elif key in old:
                    next_direction = {'schemas': 'component', 'parameters': 'request', 'requestBodies': 'request'}.get(key, 'response') if path == ['components'] else direction
                    self.compare(old[key], fresh[key], child, next_direction, map=bool(path and path[-1] == 'components'))
            elif key == 'required':
                self.compare_required(old.get(key), fresh.get(key), child, direction)
            elif key == 'parameters' and path != ['components']:
                self.compare_parameters(old.get(key, []), fresh.get(key, []), child)
            elif key == 'requestBody':
                if key not in fresh:
                    self.error(child, '기존 요청 본문 삭제')
                elif key in old:
                    self.compare(old[key], fresh[key], child, 'request')
                else:
                    body = self.dereference(self.new, fresh[key])
                    if not isinstance(body, dict) or body.get('required') is True:
                        self.error(child, '필수 요청 본문 추가 또는 참조 불명')
            elif key not in fresh:
                self.error(child, '기존 필드·조건 삭제')
            elif key not in old:
                if key in self.CONSTRAINTS:
                    self.error(child, '기존 계약에 제약 추가')
            elif key in ('allOf', 'anyOf', 'oneOf') and isinstance(old[key], list) and isinstance(fresh[key], list):
                candidates = fresh[key].copy()
                compatible = len(old[key]) == len(candidates)
                for schema in old[key]:
                    found = False
                    for index, candidate in enumerate(candidates):
                        errors, visited = self.errors, self.visited
                        self.errors, self.visited = [], visited.copy()
                        try:
                            self.compare(schema, candidate, child, direction)
                            found = not self.errors
                        finally:
                            self.errors, self.visited = errors, visited
                        if found:
                            candidates.pop(index)
                            break
                    compatible = compatible and found
                if not compatible:
                    self.error(child, '기존 schema 조합 변경')
            elif key in ('enum', 'type', 'security') and isinstance(old[key], list) and isinstance(fresh[key], list):
                if self.unordered(old[key]) != self.unordered(fresh[key]):
                    self.error(child, '기존 조건 변경')
            else:
                self.compare(old[key], fresh[key], child, 'request' if key == 'requestBodies' else direction,
                             map=key in self.MAPS or path == ['components'] and key == 'parameters')

    def compare_required(self, old, fresh, path, direction):
        if isinstance(old, list) or isinstance(fresh, list):
            left, right = [] if old is None else old, [] if fresh is None else fresh
            if not isinstance(left, list) or not isinstance(right, list):
                self.error(path, 'required 형식 변경')
            elif direction == 'request' and set(right) - set(left):
                self.error(path, '요청 필수 필드 추가: ' + ', '.join(sorted(set(right) - set(left))))
            elif direction == 'response' and set(left) - set(right):
                self.error(path, '응답 필수 보장 제거: ' + ', '.join(sorted(set(left) - set(right))))
        elif (old or False) != (fresh or False):
            self.error(path, '필수 여부 변경')

    def compare_parameters(self, old, fresh, path):
        if not isinstance(old, list) or not isinstance(fresh, list):
            self.error(path, 'parameters 형식 변경')
            return
        def index(parameters, spec):
            result = {}
            for parameter in parameters:
                resolved = self.dereference(spec, parameter) or {}
                result[(resolved.get('in'), resolved.get('name'))] = parameter
            return result
        left, right = index(old, self.old), index(fresh, self.new)
        for identity, parameter in left.items():
            if identity not in right:
                self.error(path + list(identity), '기존 요청 파라미터 삭제')
            else:
                self.compare(parameter, right[identity], path + list(identity), 'request')
        for identity in right.keys() - left.keys():
            parameter = self.dereference(self.new, right[identity])
            if not isinstance(parameter, dict) or parameter.get('required') is True:
                self.error(path + list(identity), '필수 요청 파라미터 추가 또는 참조 불명')
