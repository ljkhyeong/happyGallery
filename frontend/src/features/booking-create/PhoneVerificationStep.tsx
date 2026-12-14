import { RequiredMark } from "@/shared/ui/RequiredMark";
import { useEffect, useId, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { Form, Button, Row, Col } from "react-bootstrap";
import { CircleCheck } from "lucide-react";
import {
  sendVerification,
  type PhoneVerificationPurpose,
} from "./api";
import { ErrorAlert } from "@/shared/ui";
import { isValidPhone, normalizePhone, toPhoneInputValue } from "@/shared/validation/phone";
import { useBotProtection } from "@/features/bot-protection/useBotProtection";

interface Props {
  purpose: PhoneVerificationPurpose;
  onVerified: (phone: string, code: string) => void;
  onReset?: () => void;
  /** 바깥 패널이 제목을 이미 보여 주면 생략한다. */
  title?: string;
  description?: string;
  initialPhone?: string;
  lockPhone?: boolean;
  confirmLabel?: string;
  confirming?: boolean;
  confirmDisabled?: boolean;
  /**
   * 확인 뒤에도 이 칸이 화면에 남는 곳(주문서·회원가입)에서 입력이 끝났음을 알리는 문장.
   * 넘기면 확인 버튼 자리에 "입력 완료"를 보여 주고, 인증번호를 고치거나 다시 받으면 되돌린다.
   */
  confirmedNote?: string;
}

export function PhoneVerificationStep({
  purpose,
  onVerified,
  onReset,
  title,
  description,
  initialPhone = "",
  lockPhone = false,
  confirmLabel = "확인",
  confirming = false,
  confirmDisabled = false,
  confirmedNote,
}: Props) {
  const isSignup = purpose === "SIGNUP";
  const fieldId = useId();
  const [phone, setPhone] = useState(normalizePhone(initialPhone));
  const [code, setCode] = useState("");
  const [sent, setSent] = useState(false);
  const [confirmed, setConfirmed] = useState(false);
  const [touched, setTouched] = useState(false);
  const botProtection = useBotProtection("phone_verification");

  useEffect(() => {
    setPhone(normalizePhone(initialPhone));
  }, [initialPhone]);

  const sendMutation = useMutation({
    mutationFn: () => sendVerification({ phone, purpose }, botProtection.token),
    onMutate: () => {
      setCode("");
      setSent(false);
      setConfirmed(false);
      onReset?.();
    },
    onSuccess: () => {
      setSent(true);
    },
    onSettled: botProtection.reset,
  });

  const phoneValid = isValidPhone(phone);
  const showPhoneError = touched && phone.length > 0 && !phoneValid;
  const normalizedCode = code.trim();
  const phoneErrorId = `${fieldId}-phone-error`;

  return (
    <div aria-busy={sendMutation.isPending || confirming}>
      {title && <h6 className="mb-3">{title}</h6>}
      {description && <p className="text-muted-soft small mb-3">{description}</p>}
      <ErrorAlert error={sendMutation.error} />

      <Row className="g-2 align-items-end mb-3">
        <Col xs={12} sm={8}>
          <Form.Group controlId={`${fieldId}-phone`}>
            <Form.Label>휴대폰 번호{isSignup && <RequiredMark />}</Form.Label>
            <Form.Control
              required={isSignup}
              type="tel"
              inputMode="numeric"
              autoComplete="tel-national"
              value={phone}
              onChange={(e) => setPhone(toPhoneInputValue(e.target.value))}
              onPaste={(event) => {
                const pastedPhone = normalizePhone(event.clipboardData.getData("text"));
                if (pastedPhone.length <= 11) {
                  event.preventDefault();
                  setPhone(pastedPhone);
                }
              }}
              onBlur={() => setTouched(true)}
              placeholder="01012345678"
              disabled={sent || lockPhone || sendMutation.isPending || confirming}
              isInvalid={showPhoneError}
              aria-invalid={showPhoneError}
              aria-describedby={showPhoneError ? phoneErrorId : undefined}
            />
            <Form.Control.Feedback id={phoneErrorId} type="invalid">
              01로 시작하는 10~11자리 번호를 입력하세요.
            </Form.Control.Feedback>
          </Form.Group>
        </Col>
        <Col xs={12} sm={4}>
          <Button
            type="button"
            variant="outline-primary"
            className="w-100"
            disabled={!phoneValid || !botProtection.ready || sendMutation.isPending || confirming}
            onClick={() => sendMutation.mutate()}
          >
            {sendMutation.isPending ? "발송 중..." : sent ? "재발송" : "인증번호 발송"}
          </Button>
        </Col>
      </Row>
      {botProtection.challenge}

      {sent && (
        <>
          <Row className="g-2 align-items-end">
            <Col xs={12} sm={8}>
              <Form.Group controlId={`${fieldId}-code`}>
                <Form.Label>인증번호{isSignup && <RequiredMark />}</Form.Label>
                <Form.Control
                  required={isSignup}
                  value={code}
                  disabled={confirming}
                  onChange={(e) => {
                    setCode(e.target.value);
                    if (confirmed) {
                      setConfirmed(false);
                      onReset?.();
                    }
                  }}
                  placeholder="인증번호 입력"
                  inputMode="numeric"
                  autoComplete="one-time-code"
                />
              </Form.Group>
            </Col>
            <Col xs={12} sm={4}>
              {confirmed && !confirming ? (
                <p className="phone-verification-done-badge">
                  <CircleCheck size={16} aria-hidden="true" />
                  입력 완료
                </p>
              ) : (
                <Button
                  type="button"
                  variant="primary"
                  className="w-100"
                  disabled={!normalizedCode || confirming || confirmDisabled}
                  onClick={() => {
                    onVerified(phone, normalizedCode);
                    if (confirmedNote) setConfirmed(true);
                  }}
                >
                  {confirming ? "확인 중..." : confirmLabel}
                </Button>
              )}
            </Col>
          </Row>
          {confirmed && confirmedNote && (
            <p className="phone-verification-done" role="status">{confirmedNote}</p>
          )}
        </>
      )}
    </div>
  );
}
