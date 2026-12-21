#!/usr/bin/env bash
# Mac의 임시 MySQL 두 개와 1회용 키만 사용한다. 운영 서버나 실제 백업에 접근하지 않는다.
set -euo pipefail
umask 077
cd "$(dirname "$0")/../.."
for tool in age age-keygen mysqlbinlog docker; do command -v "$tool" >/dev/null; done
image=$(awk '$1=="image:" && $2~/^mysql:8[.]4[.]/ {print $2}' deploy/k3s/base/mysql.yaml)
docker image inspect "$image" >/dev/null
work=$(mktemp -d)
src=
dst=
cleanup() {
  for id in "$src" "$dst"; do
    if [[ -n "$id" ]]; then docker rm -fv "$id" >/dev/null; fi
  done
  rm -rf -- "$work"
}
trap cleanup EXIT
start_mysql() {
  docker run -d --pull never --network none --tmpfs /var/lib/mysql:rw,size=768m \
    -e MYSQL_ALLOW_EMPTY_PASSWORD=yes "$image" --skip-networking --event-scheduler=OFF
}
query() {
  docker exec "$1" mysql --no-defaults -uroot -BN -e "$2"
}
src=$(start_mysql)
dst=$(start_mysql)
for id in "$src" "$dst"; do
  for ((i=0;i<90;i++)); do
    if docker exec "$id" sh -c 'test "$(cat /proc/1/comm)" = mysqld' &&
       query "$id" 'SELECT 1' >/dev/null 2>&1; then break; fi
    sleep 1
  done
  query "$id" 'SELECT 1' >/dev/null
done
age-keygen -o "$work/key" 2>/dev/null
recipient=$(age-keygen -y "$work/key")
query "$src" 'CREATE DATABASE drill; CREATE TABLE drill.orders(id INT PRIMARY KEY, amount INT);
  INSERT INTO drill.orders VALUES(1,100);'
docker exec "$src" mysqldump --single-transaction --quick --source-data=2 --no-tablespaces \
  --set-gtid-purged=OFF --skip-lock-tables --databases drill -uroot |
  gzip | age -r "$recipient" -o "$work/full.age"
age -d -i "$work/key" "$work/full.age" | gzip -d > "$work/full.sql"
read -r file start < <(sed -n "s/^-- CHANGE REPLICATION SOURCE TO SOURCE_LOG_FILE='\([^']*\)', SOURCE_LOG_POS=\([0-9]*\).*/\1 \2/p" "$work/full.sql")
query "$src" 'INSERT INTO drill.orders VALUES(2,250); UPDATE drill.orders SET amount=90 WHERE id=1;'
read -r last stop rest < <(query "$src" 'SHOW BINARY LOG STATUS')
[[ "$file" == "$last" && "$file" =~ ^binlog\.[0-9]+$ && $stop -gt $start ]]
query "$src" 'DELETE FROM drill.orders;'
docker exec "$src" head -c "$stop" "/var/lib/mysql/$file" |
  gzip | age -r "$recipient" -o "$work/log.age"
docker rm -fv "$src" >/dev/null
src=
docker exec -i "$dst" mysql --no-defaults -uroot < "$work/full.sql"
totals='SELECT CONCAT(COUNT(*),"/",SUM(amount)) FROM drill.orders'
[[ $(query "$dst" "$totals") == '1/100' ]]
age -d -i "$work/key" "$work/log.age" | gzip -d > "$work/$file"
mysqlbinlog --no-defaults --verify-binlog-checksum --start-position="$start" --stop-position="$stop" "$work/$file" |
  docker exec -i "$dst" mysql --no-defaults -uroot
[[ $(query "$dst" "$totals") == '2/340' ]]
query "$dst" 'CHECK TABLE drill.orders' | grep -q 'status.*OK'
echo "전체 복원 1건/100, 시점 복원 2건/340, 이후 삭제 제외 ($file $start~$stop)"
