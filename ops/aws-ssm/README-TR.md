# Stellcodex AWS / GitHub / SSM – onay bekleyen bağlantı paketi
16.12.2026 (TR). Hedef: eu-north-1, hesap sahibinin seçtiği tek EC2 örneği. Depo: stellcodex/infra (public, main).
Bu paket dağıtılmamıştır. AWS konsoluna bu çalışma ortamından erişim 403; AWS canlı doğrulaması yoktur.
Mevcut SSH ve canlı Stellcodex hizmetleri değiştirilmez. Paket CPU/RAM/disk erişiminin güvenli bağlantı testi yapar; Docker veya uygulama kurmaz, veri okumaz/taşımaz.

## Onay 1: AWS hazırlığı (yetkili hesap sahibi)
1. Stockholm EC2 ekranında doğru örnek kimliğini ve mevcut IAM rolünü kontrol edin. Rol varsa DEĞİŞTİRMEYİN; mevcut izinleri inceleyip ayrı bir öneri isteyin. Rol yoksa aşağıdaki adımlar geçerlidir.
2. IAM > Identity providers: token.actions.githubusercontent.com zaten varsa yeniden oluşturmayın, audience sts.amazonaws.com olduğunu doğrulayın. Yoksa OpenID Connect sağlayıcısı olarak https://token.actions.githubusercontent.com ve audience sts.amazonaws.com ekleyin. Statik AWS access key yok.
3. Stockholm CloudFormation > Create stack > With new resources > Upload a template file: ops/aws-ssm/ssm-bootstrap.yml. Ad: stellcodex-ssm-bootstrap. TargetInstanceId olarak onaylı Stockholm örnek kimliğini girin. OidcSubject değerini gerçek GitHub OIDC subject formatına göre seçin (varsayılan eski biçim; immutable claim kullanılıyorsa ikinci değer). AWS değişiklik önizlemesini inceleyin. IAM kaynakları oluşturma onayı gereklidir; doğrudan EC2, VPC, disk veya uygulama kaynakları oluşturulmaz.
4. Stack tamamlanınca Outputs'tan InstanceProfileName ve GitHubRoleArn alın. EC2 > instance > Actions > Security > Modify IAM role: mevcut rol yoksa yeni InstanceProfileName'i seçin. Önceki SSH bağlantısı korunur. Agent ve dışa HTTPS 443 ile SSM/ssmmessages erişimi gerekir. Gerekirse Ubuntu AMI'de SSM Agent çalışıyor mu kontrol edin; henüz yazılım yüklemeyin.
5. Systems Manager > Fleet Manager / Managed nodes: doğru instance Online görünene kadar bekleyin. Değilse IAM bağlantısı, outbound HTTPS/DNS, agent durumu incelenir. SSH kuralını genişletmeyin.
6. Systems Manager > Run Command > Run command: yalnızca Stellcodex-Stockholm-HealthProbe-v1, sürüm 1, tek hedef instance. Beklenen: Success ve STELLCODEX_SSM_OK. Bu bir bağlantı testi; üretim hizmeti kabul testi değildir.

## Onay 2: GitHub ve Sok koordinasyonu
ÖNCE GitHub Settings > Environments: aws-ssm-diagnostics oluşturun; sadece ops/aws-ssm-bootstrap branch'ine izin verin. Required reviewers: hesap sahibi; admin bypass kapalı; mümkünse self-review engelli (ikinci yetkili başlatır, sahibi onaylar). Tek yetkili sahip ise self-review kısıtı uygulamadan önce süreç ayrıca onaylanmalı; onay kapısı kaldırılmamalı.
Environment secret AWS_SSM_TARGET_INSTANCE_ID: onaylı EC2 örneği (tam kimlik). Environment secret AWS_SSM_PROBE_ROLE_ARN: CloudFormation çıktısı (gizli AWS access key DEĞİL).
Branch protection / ruleset ile bu dalda yetkisiz yazmaları engelleyin. Public depoda Actions logları herkese açık olabilir: bu iş yalnız PASS/FAIL basar; sistem çıktısı ve kimlik bilgileri basılmaz. IAM rolünün GetCommandInvocation yetkisi AWS kaynak bazında daraltılamıyor; Stockholm bölgesiyle sınırlandırılmıştır, aynı hesaptaki başka komutların kimliği biliniyorsa çıktısını okuma riski kalır. Bu risk kabul edilmiyorsa otomatik doğrulama rolünü oluşturmayın; AWS konsolundan elle doğrulayın. Hesap ayrımı daha güvenli.
1. Ayrı ops/aws-ssm-bootstrap dalı oluşturulmuştur. AWS tarafı ve GitHub Environment koruması doğrulandıktan sonra ops/aws-ssm/aws-ssm-diagnostics.yml.pending içeriğini .github/workflows/aws-ssm-diagnostics.yml olarak ekleyin. Bu aday şu an çalıştırılabilir workflow değildir; geri kalan dosyaları değiştirmeyin.
2. Sadece bu dal ve dosya için push tetikleyicisi vardır; ortam sahibi onayı olmadan çalışmayacak şekilde korumaları önceden kurun. workflow_dispatch default branch'te kayıtlı olmadığı sürece UI'dan kullanılamaz; ilk test dal push ile tasarlanmıştır. Main'e merge yapılmaz.
3. GitHub Actions job: geçici OIDC rolü (900 saniye), sadece sabit SSM dokümanı ve hedef instance, command sonucu doğrulama. Kullanıcı komutu/input yok; PR ve fork tetikleyicisi yok. AWS dokümanı değiştirme, IAM, EC2 aç/kapat, deploy, SSH, secrets ve Session Manager yetkileri yok. AWS SSM shell varsayılan olarak root çalıştırabilir; bu nedenle genel AWS-RunShellScript yetkisi VERİLMEMİŞTİR.
4. GitHub workflow run ve AWS Run Command kaydında Success doğrulanır. Başarı yoksa başarısızlığı raporlayın; üretim değişikliği yok. Connector şu an run dispatch API sunmuyor, ilk push veya GitHub UI'dan owner yetkisi gerekir.
5. Sok ve ChatGPT aynı ops kaydı/issue üzerinde çalışır: owner karar verir; Sok uygulama geliştirir; ChatGPT bağımsız inceleme/test yapar. Bir iş için tek uygulayıcı ve tek ortam kilidi. concurrency yalnız aynı depo workflow'larını serileştirir; Sok'un başka depodaki işlemlerini engellemez. Canlı işlemleri owner onayı ve ayrı workflow / harici ortak kilit tasarlanmadan başlatmayın. Sok ile doğrudan oturum senkronizasyonu doğrulanmamıştır.

## Geri dönüş
- GitHub Environment secret kaldırma, rolün trust ilişkisinin kaldırılması ve mevcut STS oturumlarını iptal etme (owner onayı).
- Başlatılan probe'un tamamlanmasını AWS konsolundan doğrulayın.
- Bu paketle eklenen instance profile'ı kaldırmak için EC2'de yalnız yeni profil ilişkilendirmesini geri alın; mevcut/önceki rol varsa onu koruyun. Sonra stack kaynaklarını inceleyip yalnız bu pakete aitse kaldırın. Paylaşılan OIDC sağlayıcısını silmeyin. SSH bağlantısı korunur.
- Üretim deploy, servis restart, apt upgrade, Docker kurulum, EBS/S3/CloudWatch kurulumu bu kapsamda değildir. Ek maliyetli kaynak yaratmayın. Sunucunun mevcut çalışmasından doğan maliyet devam eder.
- AWS CF change set, IAM Access Analyzer ve canlı OIDC/SSM testi yapılmadan gerçek bağlantı başarılı sayılmaz.

## Kaynaklar
- https://docs.aws.amazon.com/systems-manager/latest/userguide/setup-instance-permissions.html
- https://docs.aws.amazon.com/systems-manager/latest/userguide/run-command-setting-up.html
- https://docs.aws.amazon.com/service-authorization/latest/reference/list_ssm.html
- https://docs.aws.amazon.com/systems-manager/latest/userguide/agent-install-ubuntu-64-snap.html
- https://docs.github.com/en/actions/how-tos/secure-your-work/security-harden-deployments/oidc-in-aws
- https://github.com/stellcodex/infra/blob/main/README.md

## Dal durumu (güncelleme)
Açık GitHub deposunda sunucu kimliğini yayımlamamak için sabit kimlik yerine CloudFormation parametresi + GitHub environment secret kullanılır. IAM politikası yine yalnızca seçilen tek instance ARN’sini kapsar. AWS rolü/ortam onayı yokken workflow etkinleştirilmez.
