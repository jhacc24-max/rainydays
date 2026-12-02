# Lluvia en Trujillo

La portada, el mapa y la vigilancia toman como referencia **VXP3+R3X, Trujillo**. El radio inicial es 10 km. Se evalúan las zonas con datos dentro de ese radio. La malla de un modelo global puede abarcar varios distritos. El selector del mapa también muestra quebradas y zonas más alejadas.

## Avisos en el celular

En **Avisos**, pulsa **Activar avisos en este dispositivo** para recibir notificaciones mientras la web esté abierta. También puedes recibirlas con la web cerrada mediante la app ntfy.

1. En la app ntfy, suscríbete a un tema de nombre largo y aleatorio. En el servicio público, quien conozca ese nombre puede leer o publicar avisos.
2. En GitHub, abre **Settings → Secrets and variables → Actions → New repository secret**. Guarda el nombre del tema en **RAIN_NTFY_TOPIC**. El envío mediante este flujo requiere que ese tema permita publicar con la configuración elegida.
3. En **Actions**, ejecuta **Deploy Lluvia Trujillo PWA to GitHub Pages**. El envío se evalúa con cada pronóstico generado y con la programación horaria de GitHub. Los tiempos de entrega dependen de GitHub, las fuentes y ntfy. Para apagar este canal, elimina el secreto.

El umbral de probabilidad es estrictamente superior al 50 %. La regla alternativa requiere al menos tres centros con 0,1 mm o más en la misma zona y hora. Las dos variantes de ECMWF representan un centro. El aviso informa los modelos disponibles para esa hora. Las ventanas son hasta 3 h, entre 3 y 5 h, esta noche de 18 a 06 h y el siguiente día calendario en Perú. Los reportes de lluvia de SPRU tienen su propia hora, distancia y un máximo de 90 minutos de antigüedad. Los avisos oficiales de quebradas se consultan en el mapa.

## Registro

En **Registro** puedes guardar el acumulado diario de tu pluviómetro en el punto. Se compara con la previsión archivada el día anterior para las mismas 24 horas. Una lectura de cero es válida. Cuando falta una medición o una previsión completa se indica en pantalla. Las mediciones manuales se guardan en ese navegador. El METAR de Huanchaco se muestra aparte.

## Ejecución local

Con Python 3.12 instala pandas y requests, ejecuta `python weathernext_pipeline.py` y luego `python server.py --host 127.0.0.1`. Abre http://localhost:8080. Las publicaciones de GitHub Pages obtienen el reporte METAR durante el despliegue. Las pruebas se ejecutan con `python -m unittest discover` y `node --test tests/rain-watch.test.cjs`.

## Aplicar el paquete de actualización

Guarda `rainydays-senamhi.bundle` junto a la carpeta clonada del repositorio. Desde esa carpeta, con tus cambios locales guardados, ejecuta:

```powershell
git switch main
git pull --ff-only
git fetch ../rainydays-senamhi.bundle refs/heads/rainydays-senamhi
git merge --ff-only FETCH_HEAD
git push origin main
```

La pestaña Actions de GitHub muestra el resultado del despliegue. Si Git indica que las ramas han divergido, conserva los cambios publicados y revisa la integración antes de continuar.

## SENAMHI a tres días

El despliegue consulta las tres fechas del distrito de Trujillo en el Observatorio. Las temperaturas y los símbolos son del SENAMHI. El máximo horario de probabilidad y el acumulado de 24 horas son del pronóstico de Rainydays. La ficha diaria se excluye del cálculo de los votos horarios. Se conserva la hora de consulta y cada día caduca a medianoche en Perú.

Para actualizar la ficha en el servidor local, con Google Chrome instalado, ejecuta `python -m pip install playwright tzdata` y `python scripts/senamhi.py`. Si cambia el visor o falla la consulta se conserva el archivo anterior. En GitHub Actions la consulta ocurre en el flujo de despliegue. El HTML independiente y el APK buscan las nuevas fichas en GitHub Pages.
