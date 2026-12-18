# Üretim preflight erişimi

Bu düzenek GitHub Actions üzerinden tek EC2 hedefindeki mevcut `/root/workspace/ops/preflight_context_guard.sh` betiğini çağırır. Çalışma kopyası commit’i ve betiğin SHA-256 özeti dağıtım sırasında sabitlenir. Başarılı SSM durumu, betiğin sıfır çıkış kodu ve tam `CONTEXT_OK=1` satırına bağlıdır. GitHub rolü yalnızca bu SSM belgesini gönderir ve ayrı CloudWatch grubundan komutun durum olayını okur. Ham betik çıktısı mühürlenmiş SSM sonucuna taşınmaz. Mevcut SSM bağlantı probu ve EC2 instance profili bu şablondan bağımsızdır.

## Etkinleştirme

1. AWS’de üretim CAD servisinin o EC2 örneğini kullandığını ve örneğin Systems Manager’da çevrimiçi olduğunu doğrula. Yetkili canlı kaynaktan `git -C /root/workspace rev-parse HEAD` ve `sha256sum /root/workspace/ops/preflight_context_guard.sh` sonuçlarını al. İncelenmiş Git commit’i ve betik içeriğiyle eşleştir.
2. GitHub’da `aws-production-preflight` ortamını oluştur. Dağıtım dalı olarak yalnız `main` seç, yetkili inceleyici tanımla ve yönetici onay atlamasını kapat. `main` dalına yazma yetkisini inceleme sürecine tabi tut. AWS OIDC sağlayıcısı `token.actions.githubusercontent.com` mevcut olmalı. Stack’te ortamın kullandığı tam OIDC konu biçimini seç.
3. İzinli AWS oturumuyla, üretim örneğinin bölgesinde `stack.yml` için bir CloudFormation change set oluştur. `TargetInstanceId`, `ApprovedSourceCommit` ve `ApprovedScriptSha256` değerlerini gir. Change set’in yalnız sabit belgeyi, GitHub rolünü ve durum iletim kaynaklarını oluşturduğunu doğrula. İncelemeden sonra uygula. Stack dosyasına hesap, örnek veya kimlik bilgisi yazma.
4. Stack çıktılarından GitHub ortamına şu değerleri gir.

   | Çıktı | GitHub ortamı |
   | --- | --- |
   | `RoleArn` | Secret `AWS_PREFLIGHT_ROLE_ARN` |
   | `InstanceId` | Secret `AWS_PREFLIGHT_INSTANCE_ID` |
   | `DocumentName` | Variable `AWS_PREFLIGHT_DOCUMENT` |
   | `LogGroup` | Variable `AWS_PREFLIGHT_LOG_GROUP` |
   | `Region` | Variable `AWS_PREFLIGHT_REGION` |

5. İş akışı `main` üzerinde incelemeden geçtikten sonra **AWS production context preflight** iş akışını elle başlat. GitHub ortam inceleyicisi çalıştırmayı onaylar. Sonucun UTC zamanını, üretim için onaylı kaynak commit’ini ve GitHub çalıştırma bağlantısını devir kaydına işle. `CONTEXT_OK=1` yalnız bağlam ön kontrolünü doğrular. Üretim 503 araştırması için mevcut istek ve servis günlüklerine ayrı, salt okunur erişim gerekir.

Geri alma için önce GitHub ortamındaki rol bağlantısını kaldır, ardından yalnız bu düzenek için oluşturulan CloudFormation stack’ini kaldır.
