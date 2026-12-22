@echo off
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
echo ===============================================================
echo   KET NOI YOUTUBE OAUTH CHO CHE DO AUTOPILOT 100%% (1 LAN DUY NHAT)
echo ===============================================================
echo   1. hokai_keizai_jp     (@HokaiKozoJP - Nhat Ban)
echo   2. rozsadny_portfel_pl (@Rozsadny_Portfel - Ba Lan)
echo   3. map_keizai_jp       (@ChizuKeizaiJP - Ban do Nhat)
echo   4. kosmos_nauka_pl     (@CiszaKosmosuPL - Vu tru Ba Lan)
echo   5. mapa_ekonomii_pl    (@MapaEkonomiiPL - Ban do Ba Lan)
echo   6. goc_nhin_vu         (@gocnhinvu - Viet Nam)
echo   7. kosmos_wissen_de    (@StilleDesKosmosDE - Vu tru Duc)
echo   8. klartext_kasse_de   (@KlartextKasseDE - Kinh te ^& Tieu dung Duc)
echo   9. otonano_tomoshibi_jp (@OtonaNoTomoshibi - Truyen doc Nhat)
echo  10. doboku_shikumi_jp   (@NihonNoHatsumei - Phat minh Nhat)
echo  11. saida_simri_ko      (@saida_simri_ko - Tam ly hoc Han Quoc)
echo ===============================================================
set /p choice="Nhap so thu tu kenh can cap quyen (1-11): "

set CHANNEL=
if "%choice%"=="1" set CHANNEL=hokai_keizai_jp
if "%choice%"=="2" set CHANNEL=rozsadny_portfel_pl
if "%choice%"=="3" set CHANNEL=map_keizai_jp
if "%choice%"=="4" set CHANNEL=kosmos_nauka_pl
if "%choice%"=="5" set CHANNEL=mapa_ekonomii_pl
if "%choice%"=="6" set CHANNEL=goc_nhin_vu
if "%choice%"=="7" set CHANNEL=kosmos_wissen_de
if "%choice%"=="8" set CHANNEL=klartext_kasse_de
if "%choice%"=="9" set CHANNEL=otonano_tomoshibi_jp
if "%choice%"=="10" set CHANNEL=doboku_shikumi_jp
if "%choice%"=="11" set CHANNEL=saida_simri_ko

if "%CHANNEL%"=="" (
    echo Lua chon khong hop le.
    pause
    exit /b 1
)

echo.
echo Dang mo trinh duyet cap quyen cho kenh: %CHANNEL% ...
"D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\youtube_publisher.py" oauth-login --channel %CHANNEL%
echo.
pause
