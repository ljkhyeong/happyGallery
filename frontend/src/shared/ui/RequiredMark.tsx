import { Asterisk } from "lucide-react";

export function RequiredMark() {
  return <Asterisk className="text-danger" size="1em" strokeWidth={3} aria-hidden="true" />;
}

export function RequiredFieldsHint() {
  return (
    <p className="small text-muted mb-3">
      <RequiredMark /> 별표는 필수 입력 항목을 뜻합니다.
    </p>
  );
}
