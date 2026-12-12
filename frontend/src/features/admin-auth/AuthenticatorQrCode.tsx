import { useMemo } from "react";
import QRCode from "qrcode";
import { Alert } from "react-bootstrap";

interface Props {
  provisioningUri: string;
}

export function AuthenticatorQrCode({ provisioningUri }: Props) {
  const qrCode = useMemo(() => {
    try {
      const { modules } = QRCode.create(provisioningUri, {
        errorCorrectionLevel: "M",
      });
      const margin = 4;
      const squares: string[] = [];
      for (let row = 0; row < modules.size; row++) {
        for (let column = 0; column < modules.size; column++) {
          if (modules.data[row * modules.size + column]) {
            squares.push(`M${column + margin} ${row + margin}h1v1h-1z`);
          }
        }
      }
      return { size: modules.size + margin * 2, path: squares.join("") };
    } catch {
      return undefined;
    }
  }, [provisioningUri]);

  if (!qrCode) {
    return <Alert variant="warning">QR 코드를 만들지 못했습니다. 등록 키를 직접 입력해 주세요.</Alert>;
  }

  return (
    <svg
      role="img"
      aria-label="인증 앱 등록 QR 코드"
      viewBox={`0 0 ${qrCode.size} ${qrCode.size}`}
      width={224}
      height={224}
      style={{ maxWidth: "100%", height: "auto" }}
      shapeRendering="crispEdges"
    >
      <rect width={qrCode.size} height={qrCode.size} fill="#fff" />
      <path d={qrCode.path} fill="#000" />
    </svg>
  );
}
