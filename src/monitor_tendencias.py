"""Monitor RNID 2026: distingue víctimas de delitos registrados."""
from pathlib import Path
import re
import unicodedata
import pandas as pd

MESES = 'Enero Febrero Marzo Abril Mayo Junio Julio Agosto Septiembre Octubre Noviembre Diciembre'.split()
ALIAS = {a: i for i,m in enumerate(MESES,1) for a in (m.lower(),m[:3].lower())}
ALIAS.update({'sept':9,'set':9,'setiembre':9})
ARCHIVO = '14_delitos_municipales_mensuales.csv'
BASE = Path(__file__).resolve().parents[1]

def norm(s):
    return ' '.join(''.join(c for c in unicodedata.normalize('NFKD', str(s)) if not unicodedata.combining(c)).lower().split())

def meses_del_archivo(archivo, df):
    nombre = norm(Path(archivo).stem)
    m = re.search(r'[-_ ]([a-z]+)[-_ ]?2026(?:[ _-]+\(?\d+\)?)?$', nombre)
    if not m or m[1] not in ALIAS:
        raise ValueError(f'No se reconoce el corte RNID 2026: {archivo}')
    meses = MESES[:ALIAS[m[1]]]
    faltan = set(meses) - set(df.columns)
    if faltan:
        raise ValueError(f'Faltan columnas mensuales: {sorted(faltan)}')
    for mes in meses:
        if not pd.to_numeric(df[mes],errors='coerce').notna().any():
            raise ValueError(f'El mes publicado {mes} no contiene datos numéricos.')
    return meses

def generar_delitos():
    candidatos = []
    for p in (BASE/'data'/'raw').rglob('*'):
        if p.suffix.lower() not in ('.csv','.xlsx'):
            continue
        m = re.fullmatch(r'rnid[-_]delitos[-_]municipal[-_]2026[-_]([a-z]+)[-_ ]?2026', norm(p.stem))
        if m and m[1] in ALIAS:
            candidatos.append((ALIAS[m[1]],p.stat().st_mtime,str(p),p))
    if not candidatos:
        print('Monitor: sin base municipal de delitos; se mantiene la vista de víctimas.')
        return
    corte,_,_,p = max(candidatos)
    if p.suffix.lower()=='.xlsx':
        df=pd.read_excel(p)
    else:
        try: df=pd.read_csv(p,encoding='utf-8-sig',low_memory=False)
        except UnicodeDecodeError: df=pd.read_csv(p,encoding='latin-1',low_memory=False)
    df.columns=[norm(c) for c in df.columns]
    df=df.rename(columns={m.lower():m for m in MESES})
    cols=['municipio','tipo de delito','subtipo de delito']
    meses=meses_del_archivo(p,df)
    faltan=set(cols+['entidad'])-set(df.columns)
    if faltan: raise ValueError(f'Columnas RNID delitos faltantes: {sorted(faltan)}')
    df=df[df['entidad'].map(norm).eq('tabasco')].copy()
    if 'ano' in df: df=df[pd.to_numeric(df['ano'],errors='coerce').eq(2026)]
    if df.empty: raise ValueError('Sin delitos de Tabasco para 2026.')
    for m in meses:
        df[m]=pd.to_numeric(df[m],errors='raise')
        if df[m].isna().any() or (df[m]<0).any(): raise ValueError(f'Valores ausentes o negativos en {m}.')
    for c in cols: df[c]=df[c].fillna('No especificado').astype(str).str.strip()
    largo=df.melt(id_vars=cols,value_vars=meses,var_name='Mes',value_name='delitos')
    largo=largo.groupby(cols+['Mes'],as_index=False)['delitos'].sum()
    largo['Mes_num']=largo['Mes'].map(dict(zip(MESES,range(1,13))))
    largo['corte_mes']=corte
    largo['Año']=2026
    largo=largo.rename(columns=dict(zip(cols,['Municipio','Tipo de delito','Subtipo de delito'])))
    salida=BASE/'outputs'/'tables'/'analiticas'/ARCHIVO
    salida.parent.mkdir(parents=True,exist_ok=True)
    largo.to_csv(salida,index=False,encoding='utf-8-sig')
    print(f'Monitor: {p.name}, corte {meses[-1]}, {len(largo)} filas.')

def variacion(a,b):
    return (a/b-1)*100 if b else None

def resumen_serie(s):
    s=list(s)
    a=int(s[-1]); b=int(s[-2]) if len(s)>=2 else None
    r=sum(s[-3:]) if len(s)>=6 else None
    p=sum(s[-6:-3]) if len(s)>=6 else None
    t=variacion(r,p) if p is not None else None
    tendencia='Datos insuficientes'
    if p is not None:
        if p==0 and r>0: tendencia='Sin base de comparación'
        elif t is not None and abs(r-p)>=5 and t>=10: tendencia='Al alza'
        elif t is not None and abs(r-p)>=5 and t<=-10: tendencia='A la baja'
        else: tendencia='Sin cambio relevante'
    return dict(actual=a,anterior=b,variacion=variacion(a,b) if b is not None else None,acumulado=int(sum(s)),reciente=r,previa=p,trimestre=t,tendencia=tendencia)

def corte_publicado(nacional):
    meses=nacional['ultimo_mes'].dropna().astype(str).unique()
    if len(meses)!=1 or meses[0] not in MESES: raise ValueError('No se pudo verificar el corte RNID.')
    return MESES.index(meses[0])+1

def poblacion_valida(nacional):
    p=pd.to_numeric(nacional['poblacion_conapo_2026'],errors='coerce')
    return len(p)==32 and p.between(500000,20000000).all() and 115000000<=p.sum()<=145000000

def render_resumen(estatal,corte):
    import streamlit as st
    import plotly.graph_objects as go
    s=estatal.groupby('Mes_num')['homicidio_doloso'].sum().reindex(range(1,corte+1))
    if s.isna().any():
        st.warning('Serie estatal incompleta; no se calculan tendencias.')
        return
    r=resumen_serie(s)
    st.subheader('Homicidio doloso | situación de Tabasco')
    st.caption(f'Víctimas registradas · Enero–{MESES[corte-1]} 2026 · Todo Tabasco, independiente de los filtros laterales.')
    c=st.columns(4)
    c[0].metric(f'Víctimas en {MESES[corte-1]}',f"{r['actual']:,}")
    c[1].metric('Cambio mensual','N/D' if r['variacion'] is None else f"{r['variacion']:+.1f}%")
    c[2].metric('Acumulado del año',f"{r['acumulado']:,}")
    c[3].metric('Últimos 3 meses vs. 3 anteriores','N/D' if r['trimestre'] is None else f"{r['trimestre']:+.1f}%")
    fig=go.Figure()
    fig.add_bar(x=MESES[:corte],y=s.tolist(),name='Víctimas',marker_color='#711d3d',text=s.tolist(),textposition='outside')
    fig.add_scatter(x=MESES[:corte],y=s.rolling(3,min_periods=3).mean().tolist(),name='Media móvil de 3 meses',mode='lines+markers',line=dict(color='#B58F2A',width=3))
    fig.update_layout(height=400,yaxis_title='Víctimas',legend=dict(orientation='h',y=-0.2),margin=dict(t=25,b=80,l=20,r=20))
    st.plotly_chart(fig,use_container_width=True,key='monitor_homicidio')
    frase=f"En {MESES[corte-1].lower()} se registraron {r['actual']} víctimas."
    if r['anterior'] is not None: frase+=f" El mes anterior se registraron {r['anterior']}."
    if r['previa'] is not None: frase+=f" Los últimos tres meses suman {r['reciente']} frente a {r['previa']} de los tres anteriores. Tendencia descriptiva: {r['tendencia'].lower()}."
    st.info(frase)

def render_tendencias(estatal,corte,tablas_dir):
    import streamlit as st
    import plotly.express as px
    st.subheader('Monitor de tendencias')
    ruta=tablas_dir/ARCHIVO
    d=pd.read_csv(ruta) if ruta.exists() else pd.DataFrame()
    req={'corte_mes','Año','Municipio','Tipo de delito','Subtipo de delito','Mes_num','delitos'}
    if not d.empty and req.issubset(d.columns) and d['corte_mes'].eq(corte).all() and d['Año'].eq(2026).all():
        st.caption('Delitos registrados · RNID municipal · Tabasco. Unidad distinta de víctimas.')
        mun=st.selectbox('Ámbito',['Todo Tabasco']+sorted(d['Municipio'].unique().tolist()),key='monitor_mun')
        if mun!='Todo Tabasco': d=d[d['Municipio'].eq(mun)].copy()
        nivel=st.radio('Clasificación',['Tipo de delito','Subtipo de delito'],horizontal=True,key='monitor_nivel')
        d['Indicador']=d['Tipo de delito'] if nivel=='Tipo de delito' else d['Tipo de delito']+' / '+d['Subtipo de delito']
        matriz=d.groupby(['Indicador','Mes_num'])['delitos'].sum().unstack(fill_value=0).reindex(columns=range(1,corte+1),fill_value=0)
        unidad='Delitos registrados'
    else:
        st.info('Vista provisional de víctimas. Para activar todos los delitos registrados, incorpora la base municipal de delitos del mismo corte y ejecuta el actualizador.')
        cols={'homicidio_doloso':'Homicidio doloso','homicidio_culposo':'Homicidio culposo','feminicidio':'Feminicidio'}
        matriz=estatal.groupby('Mes_num')[list(cols)].sum().reindex(range(1,corte+1)).rename(columns=cols).T
        unidad='Víctimas'
    if matriz.empty or matriz.isna().any().any():
        st.warning('Serie incompleta: no se calculan tendencias.')
        return
    t=pd.DataFrame([dict(Indicador=n,**resumen_serie(s)) for n,s in matriz.iterrows()])
    c=st.columns(3)
    for col,et in zip(c,['Al alza','A la baja','Sin cambio relevante']): col.metric(et,int(t['tendencia'].eq(et).sum()))
    filtro=st.selectbox('Mostrar',['Todos','Al alza','A la baja','Sin cambio relevante','Sin base de comparación','Datos insuficientes'],key='monitor_filtro')
    v=t if filtro=='Todos' else t[t['tendencia'].eq(filtro)]
    v=v.sort_values(['variacion','actual'],ascending=[False,False],na_position='last')
    st.dataframe(v[['Indicador','anterior','actual','variacion','acumulado','trimestre','tendencia']].rename(columns={'anterior':MESES[corte-2] if corte>=2 else 'Mes anterior','actual':MESES[corte-1],'variacion':'Cambio mensual (%)','acumulado':'Acumulado','trimestre':'Cambio trimestral (%)','tendencia':'Tendencia'}).round(1),hide_index=True,use_container_width=True)
    st.caption('Regla descriptiva: cambio de al menos 10% y 5 registros entre dos bloques consecutivos de tres meses. N/D si el periodo anterior es cero. No equivale a significancia estadística.')
    if not v.empty:
        n=st.selectbox('Ver evolución',v['Indicador'].tolist(),key='monitor_serie')
        serie=pd.DataFrame({'Mes':MESES[:corte],unidad:matriz.loc[n].tolist()})
        st.plotly_chart(px.line(serie,x='Mes',y=unidad,markers=True,title=n),use_container_width=True,key='monitor_serie_chart')

if __name__=='__main__':
    generar_delitos()
