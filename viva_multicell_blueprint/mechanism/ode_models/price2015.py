"""Price/Mochan-Keef 2015 influenza in-host ODE, as cellularized by Sego et al. 2022.

VENDORED VERBATIM from the supplementary CompuCell3D package of
T.J. Sego, E.D. Mochan, G.B. Ermentrout, J.A. Glazier, "A multiscale multicellular
spatiotemporal model of local influenza infection and immune response",
J. Theor. Biol. 532 (2022) 110918, doi:10.1016/j.jtbi.2021.110918 -- file
``Source Code/ImmuneModel/ImmuneModelLib.py`` (mmc3.zip, sha256
6a17288df4dd1b1267d3272f3dc19c676b3c0dc06d52247a2b11894208f4760a).

Two Antimony model generators, copied mechanically (no constant retyped):

* :func:`immune_model_string` -- ``FluODE_20vars``: the HYBRID model the spatial
  simulation integrates. Epithelial / immune / field equations are commented out;
  those variables are overwritten each MCS from the spatial state. The nearby
  (well-mixed) immune surrogates ``M_nb/K_nb/E_nb`` are integrated here.
* :func:`immune_model_string_ode` -- ``FluODE_20varsODE``: the complete 20-variable
  ODE, which the source runs side by side as the non-spatial REFERENCE (the black
  lines of the paper's Figs 3B, 4B, 5 and 7).

Note the two strings scale several constants differently (s_l vs s_v); that is the
source's own design (spatial vs organism-scale reference) and is preserved.
"""
from __future__ import annotations

im_model_name = "FluODE_20vars"
TOT_EC_ODE = 2.5e5          # ImmuneModelInputs.tot_ec_ODE
HILL = {"h_m": 3, "h_x": 2, "h_k": 2, "h_e": 3, "h_o": 2}


# --- verbatim: ImmuneModelLib.immune_model_string ---
def immune_model_string(tot_ec=2.5e5, hs_macro=21347.2655837073, hs_nk=225.999183404974, hs_apc=2064.80195826911,
                        hs_neutro_blood=0, hs_neutro=0, v_ini=0,
                        scale_time=1, scale_vol=1, scale_loc=1, scale_cell_vox=1):
    """
    Antimony model string generator for immune model

    :param tot_ec: total number of initial epithelial cells
    :param hs_macro: homeostatic number of macrophages
    :param hs_nk: homeostatic number of NK cells
    :param hs_apc: homeostatic number of antigen presenting cells
    :param hs_neutro_blood: homeostatic number of blood neutrophils
    :param hs_neutro: homeostatic number of tissue neutrophils
    :param v_ini: initial virus
    :param scale_time: time scaling coefficient
    :param scale_vol: global-to-patch scaling coefficient
    :param scale_loc: global-to-site scaling coefficient
    :param scale_cell_vox: cell volume scaling coefficient
    :return: Antimony model string
    """
    model_string = f"""model {im_model_name}()
        # constants
        tot_cell = {tot_ec}
        h_m = 3
        h_x = 2
        h_k = 2
        h_e = 3
        h_o = 2

        # scaling factors
        s_t = {scale_time}
        s_v = {scale_vol}
        s_l = {scale_loc}
        s_c = {scale_cell_vox}

        # signals
        D := tot_cell-H-I
        Sigma1 := a_11*T+a_12*D
        Sigma2 := Sigma1+(a_21*V)/(a_22+V)
        DI := tot_cell-H-I-DH
        R := F/(a_rf/s_l*s_v+F)

        # parameters
        a_11 = 0.00061091213762049
        a_12 = 0.0000192792875130612
        a_21 = 1.45266909729275 * s_v
        a_22 = 1478.77349187226 * s_v
        g_1 = 498.217901666102 * s_v
        g_2 = 5462.05818489935 * s_v * s_l
        d_2 = 428.253164311871 * s_l
        b_mc = 13620.4859808076 * s_t * s_v
        a_mc = 574.707608135459 * s_v
        mu_m = 0.242202409519884 * s_t
        b_m = {hs_macro}
        b_t = 61.1099298442215 * s_t
        k_1 = 0.919560555407162
        k_2 = 251.401895880346 * s_v
        d_1 = 57.0468005728478 * s_v
        mu_t = 559.245454719045 * s_t
        b_l = 2.32377371988728 * s_t
        mu_l = 2.82296559789435 * s_t
        b_lh = 0.000463779438894315
        b_c = 40.203310453199 * s_t
        mu_c = 8.99003894588318 * s_t
        b_nt = 1831199.07978509 * s_t * s_v
        a_nt = 177.556178464038 * s_v
        a_nl = 0.0466177133703488
        g_nc = 1565.77531103506 * s_t
        a_nc = 199.135063775527 * s_v
        mu_n = 0.776781658388633 * s_t
        b_xn = 609.739684621594 * s_t * s_v
        a_xn = 27277.1658907811 * s_v
        g_xi = 0.0000390938622570566 * s_t / s_v
        g_xh = 4.60945452030246E-07 * s_t / s_v
        mu_x = 235.25392576208 * s_t
        b_h = 0.0000851174198534486 * s_t
        theta = 13217.8105366859 * s_v
        g_hv = 1.41324585239137E-06 * s_t / s_l
        g_hx = 29.0380758578089 * s_t
        a_hx = 15.6825240521184 * s_v
        a_ix = 0.0611971734649656 * s_v
        g_ix = 4.6524853526203 * s_t
        g_ik = 0.0000308183563969158 * s_t
        g_ie = 0.000984984039016579 * s_t
        mu_i = 4.05042485998488 * s_t
        g_vi = 278.068781202644 * s_t
        g_vh = 0.0000121539069969014 * s_t / s_l
        g_va = 0.00109087356190614 * s_t / s_v
        g_v = 197.445019092656 * s_t
        a_v = 9.33445943442858 / s_l
        mu_v = 0.412015488642712 * s_t
        b_fi = 0.196756617697923 * s_t
        b_fp = 0.221363566856883 * s_t * s_l / s_v
        g_fi = 0.00181375452827859 * s_t / s_l
        mu_f = 112.230629642229 * s_t
        a_rf = 53.2223922879035 * s_l
        b_k = {hs_nk}
        b_kc = 212683.830671333 * s_t * s_v
        a_kc = 1356.29443420953 * s_v
        g_ki = 8.83835904194133E-09 * s_t / s_v
        mu_k = 2.20226570821557 * s_t
        b_go = 0.00267078457036687 * s_t
        a_go = 0.701154807175855 * s_v
        b_gk = 1.61001492527962 * s_t
        a_gk = 11.3762919738437 * s_v
        mu_g = 89.9382159197401 * s_t
        p_0 = 6246.50442297409 * s_t * s_v
        g_pv = 52.361340187773
        a_pv = 953.016291300287 * s_v
        g_pi = 0.0000216210269485218 / s_v
        g_p = 0.00973849483459614
        b_pg = 0.126601176697398
        a_pg = 902.666448958217 * s_v
        mu_p = 0.46572454272428 * s_t
        b_p = {hs_apc}
        b_ep = 101318.358506851 * s_t * s_v
        a_ep = 14522.3188063909 * s_v
        b_ei = 2.87556725383114E-07 * s_t / s_v
        mu_e = 0.441073272611722 * s_t
        b_op = 317070.082528766 * s_t * s_v
        a_op = 14823.8275674019 * s_v
        mu_o = 0.921060461394949 * s_t
        b_wo = 0.0092284656047177 * s_t
        a_wo = 1987.31111667007 * s_v
        mu_w = 0.936640894395778 * s_t
        b_b = 9.99860060276184 * s_t * s_v
        b_bp = 1.05601614882507E-06 * s_t / s_v / s_v
        b_0 = 56777.3326082613 * s_v
        mu_b = 0.405022167434195 * s_t
        b_a = 0.00487789881403722 * s_t * s_v
        b_ab = 0.0685940586330701 * s_t
        g_av = 0.000159387382062868 * s_t / s_v
        mu_a = 5.43215036471264 * s_t
        V0 = {v_ini}

        g_2_T = g_2 / s_l * s_v
        d_2_T = d_2 / s_l * s_v

        # Equations from Price, Mochan et al, JTB 2015
        -> NB; b_nt*T/(a_nt + a_nl*L + T) - NB*C*g_nc/(C +a_nc) - mu_n*NB
        -> N; NB*C*g_nc/(C + a_nc) - mu_n*N
        # -> M; b_mc*C^h_m/(C^h_m+a_mc^h_m) - mu_m*(M-b_m)
        # -> L; b_l*M*Sigma1/(Sigma1+(g_1*L+g_2)/(L+d_2)) - mu_l*(L - b_lh*(1-R)*H)
        # -> T; b_t*M*Sigma2/(Sigma2+(Sigma2+(g_1*L+g_2)/(L+d_2))*(k_1*L+k_2)/(L+d_1)) - mu_t*T
        -> T; b_t*M*Sigma2/(Sigma2+(Sigma2+(g_1*L+g_2_T)/(L+d_2_T))*(k_1*L+k_2)/(L+d_1)) - mu_t*T
        -> X; b_xn*N/(N+a_xn) - g_xi*I*X - g_xh*H*X - mu_x*X
        -> A; b_a + b_ab*B - g_av*A*V - mu_a*A
        # -> C; b_c*M*Sigma1/(Sigma1+(g_1*L+g_2)/(L+d_2)) - mu_c*C
        # -> I; g_hv*V*H - g_ix*I*X^h_x/(X^h_x+a_ix^h_x) - g_ik*R*I*K -g_ie*R*I*E - mu_i*(1-R)*I
        # -> H;  b_h*(1-R)*H*D*(H-theta)/tot_cell - g_hv*V*H - g_hx*H*X^h_x/(X^h_x+a_hx^h_x)
        # -> H;  b_h*(1-R)*H*D*(H-theta)/tot_cell
        # -> F; b_fi*(1-R)*I + b_fp*P - g_fi*I*F - mu_f*F
        # -> V; g_vi*(1-R)*I - g_vh*H*V - g_va*V*A - g_v*V/(1+a_v*V) - mu_v*V
        # -> DH; g_hx*H*X^h_x/(X^h_x+a_hx^h_x) - b_h*(1-R)*H*DH*(H-theta)/tot_cell
        # -> E; b_ep*P^h_e/(P^h_e+a_ep^h_e) - b_ei*R*I*E - mu_e*E
        # -> E; b_ep*P^h_e/(P^h_e+a_ep^h_e) - B_ei*E - mu_e*E
        -> B; b_b + b_bp*W*P*(b_0-B) - mu_b*B
        # -> K; b_kc*C^h_k/(C^h_k+a_kc^h_k) - g_ki*R*I*K - mu_k*(K - b_k)
        # -> K; b_kc*C^h_k/(C^h_k+a_kc^h_k) - G_ki*K - mu_k*(K - b_k)
        -> P; p_0*(g_pv*V/(a_pv+V)+g_pi*DI)*(g_p + b_pg*G/(a_pg+G)) - mu_p*(P-b_p)
        -> W; b_wo*O/(a_wo+O)*P - mu_w*W
        -> G; b_go*W/(a_go+ W)*O + b_gk*W/(a_gk+W)*K - mu_g*G
        -> O; b_op*P^h_o/(P^h_o+a_op^h_o) - mu_o*O

        # initial conditions
        NB = {hs_neutro_blood}
        N = {hs_neutro}
        M = b_m
        L = b_lh*(1-R)*tot_cell
        T = 0
        X = 0
        A = (b_a + b_ab*B)/mu_a
        C = 0
        I = 0
        H = tot_cell
        F = b_fp*b_p/mu_f
        # F = 0
        V = V0
        DH = 0
        E = b_ep/mu_e*b_p^h_e/(b_p^h_e+a_ep^h_e)
        B = (b_b+b_bp*b_p*W*b_0)/(b_bp*b_p*W+mu_b)
        K = b_k
        P = b_p
        W = b_p/mu_w*O*b_wo/(O+a_wo)
        G = (b_go*W/(a_go+ W)*O + b_gk*W/(a_gk+W)*K)/mu_g
        O = b_op/mu_o*b_p^h_o/(b_p^h_o+a_op^h_o)

        // Homogenized spatial quantities
        B_ei = 0
        G_ki = 0

        // Nearby surrogates
        // Initial values need set manually
        M_ratio = 0.0 ;
        M_nb = 0 ;
        -> M_nb; (1-M_ratio)*b_mc*C^h_m/(C^h_m+a_mc^h_m) - mu_m*(M_nb-(1-M_ratio)*b_m)
        K_ratio = 0.0 ;
        K_nb = 0.0 ;
        -> K_nb; (1-K_ratio)*b_kc*C^h_k/(C^h_k+a_kc^h_k) - G_ki*K_nb - mu_k*(K_nb - (1-K_ratio)*b_k)
        E_ratio = 0.0 ;
        E_nb = 0.0 ;
        -> E_nb; (1-E_ratio)*b_ep*P^h_e/(P^h_e+a_ep^h_e) - B_ei*E_nb - mu_e*E_nb

        end"""
    return model_string


# --- verbatim: ImmuneModelLib.immune_model_string_ode ---
def immune_model_string_ode(tot_ec=2.5e5, hs_macro=21347.2655837073, hs_nk=225.999183404974, hs_apc=2064.80195826911,
                            hs_neutro_blood=0, hs_neutro=0, v_ini=0,
                            scale_time=1, scale_vol=1, scale_loc=1, scale_cell_vox=1):
    """
    Antimony model string generator for immune model

    :param tot_ec: total number of initial epithelial cells
    :param hs_macro: homeostatic number of macrophages
    :param hs_nk: homeostatic number of NK cells
    :param hs_apc: homeostatic number of antigen presenting cells
    :param hs_neutro_blood: homeostatic number of blood neutrophils
    :param hs_neutro: homeostatic number of tissue neutrophils
    :param v_ini: initial virus
    :param scale_time: time scaling coefficient
    :param scale_vol: global-to-patch scaling coefficient
    :param scale_loc: global-to-site scaling coefficient
    :param scale_cell_vox: cell volume scaling coefficient
    :return: Antimony model string
    """
    model_string = f"""model {im_model_name + "ODE"}()
    # constants
    tot_cell = {tot_ec}
    h_m = 3
    h_x = 2
    h_k = 2
    h_e = 3
    h_o = 2
    
    # signals
    D := tot_cell-H-I
    Sigma1 := a_11*T+a_12*D
    Sigma2 := Sigma1+(a_21*V)/(a_22+V)
    DI := tot_cell-H-I-DH
    R := F/(a_rf+F)
    
    # scaling factors
    s_t = {scale_time}
    s_v = {scale_vol}
    s_l = {scale_loc}
    s_c = {scale_cell_vox}
    
    # parameters
    a_11 = 0.00061091213762049
    a_12 = 0.0000192792875130612
    a_21 = 1.45266909729275 * s_v
    a_22 = 1478.77349187226 * s_v
    g_1 = 498.217901666102 * s_v
    g_2 = 5462.05818489935 * s_v * s_v
    d_2 = 428.253164311871 * s_v
    b_mc = 13620.4859808076 * s_t * s_v
    a_mc = 574.707608135459 * s_v
    mu_m = 0.242202409519884 * s_t
    b_m = {hs_macro}
    b_t = 61.1099298442215 * s_t
    k_1 = 0.919560555407162
    k_2 = 251.401895880346 * s_v
    d_1 = 57.0468005728478 * s_v
    mu_t = 559.245454719045 * s_t
    b_l = 2.32377371988728 * s_t
    mu_l = 2.82296559789435 * s_t
    b_lh = 0.000463779438894315
    b_c = 40.203310453199 * s_t
    mu_c = 8.99003894588318 * s_t
    b_nt = 1831199.07978509 * s_t * s_v
    a_nt = 177.556178464038 * s_v
    a_nl = 0.0466177133703488
    g_nc = 1565.77531103506 * s_t
    a_nc = 199.135063775527 * s_v
    mu_n = 0.776781658388633 * s_t
    b_xn = 609.739684621594 * s_t * s_v
    a_xn = 27277.1658907811 * s_v
    g_xi = 0.0000390938622570566 * s_t / s_v
    g_xh = 4.60945452030246E-07 * s_t / s_v
    mu_x = 235.25392576208 * s_t
    b_h = 0.0000851174198534486 * s_t / s_v
    theta = 13217.8105366859 * s_v
    g_hv = 1.41324585239137E-06 * s_t / s_v
    g_hx = 29.0380758578089 * s_t
    a_hx = 15.6825240521184 * s_v
    a_ix = 0.0611971734649656 * s_v
    g_ix = 4.6524853526203 * s_t
    g_ik = 0.0000308183563969158 * s_t / s_v
    g_ie = 0.000984984039016579 * s_t / s_v
    mu_i = 4.05042485998488 * s_t
    g_vi = 278.068781202644 * s_t
    g_vh = 0.0000121539069969014 * s_t / s_v
    g_va = 0.00109087356190614 * s_t / s_v
    g_v = 197.445019092656 * s_t
    a_v = 9.33445943442858 / s_v
    mu_v = 0.412015488642712 * s_t
    b_fi = 0.196756617697923 * s_t
    b_fp = 0.221363566856883 * s_t
    g_fi = 0.00181375452827859 * s_t / s_v
    mu_f = 112.230629642229 * s_t
    a_rf = 53.2223922879035 * s_v
    b_k = {hs_nk}
    b_kc = 212683.830671333 * s_t * s_v
    a_kc = 1356.29443420953 * s_v
    g_ki = 8.83835904194133E-09 * s_t / s_v
    mu_k = 2.20226570821557 * s_t
    b_go = 0.00267078457036687 * s_t
    a_go = 0.701154807175855 * s_v
    b_gk = 1.61001492527962 * s_t
    a_gk = 11.3762919738437 * s_v
    mu_g = 89.9382159197401 * s_t
    p_0 = 6246.50442297409 * s_t * s_v
    g_pv = 52.361340187773
    a_pv = 953.016291300287 * s_v
    g_pi = 0.0000216210269485218 / s_v
    g_p = 0.00973849483459614
    b_pg = 0.126601176697398
    a_pg = 902.666448958217 * s_v
    mu_p = 0.46572454272428 * s_t
    b_p = {hs_apc}
    b_ep = 101318.358506851 * s_t * s_v
    a_ep = 14522.3188063909 * s_v
    b_ei = 2.87556725383114E-07 * s_t / s_v
    mu_e = 0.441073272611722 * s_t
    b_op = 317070.082528766 * s_t * s_v
    a_op = 14823.8275674019 * s_v
    mu_o = 0.921060461394949 * s_t
    b_wo = 0.0092284656047177 * s_t
    a_wo = 1987.31111667007 * s_v
    mu_w = 0.936640894395778 * s_t
    b_b = 9.99860060276184 * s_t * s_v
    b_bp = 1.05601614882507E-06 * s_t / s_v / s_v
    b_0 = 56777.3326082613 * s_v
    mu_b = 0.405022167434195 * s_t
    b_a = 0.00487789881403722 * s_t * s_v
    b_ab = 0.0685940586330701 * s_t
    g_av = 0.000159387382062868 * s_t / s_v
    mu_a = 5.43215036471264 * s_t
    V0 = {v_ini}
    
    # Equations from Price, Mochan et al, JTB 2015
    -> NB; b_nt*T/(a_nt + a_nl*L + T) - NB*C*g_nc/(C +a_nc) - mu_n*NB
    -> N; NB*C*g_nc/(C + a_nc) - mu_n*N
    -> M; b_mc*C^h_m/(C^h_m+a_mc^h_m) - mu_m*(M-b_m)
    -> L; b_l*M*Sigma1/(Sigma1+(g_1*L+g_2)/(L+d_2)) - mu_l*(L - b_lh*(1-R)*H)
    -> T; b_t*M*Sigma2/(Sigma2+(Sigma2+(g_1*L+g_2)/(L+d_2))*(k_1*L+k_2)/(L+d_1)) - mu_t*T
    -> X; b_xn*N/(N+a_xn) - g_xi*I*X - g_xh*H*X - mu_x*X
    -> A; b_a + b_ab*B - g_av*A*V - mu_a*A
    -> C; b_c*M*Sigma1/(Sigma1+(g_1*L+g_2)/(L+d_2)) - mu_c*C
    -> I; g_hv*V*H - g_ix*I*X^h_x/(X^h_x+a_ix^h_x) - g_ik*R*I*K -g_ie*R*I*E - mu_i*(1-R)*I
    -> H;  b_h*(1-R)*H*D*(H-theta)/tot_cell - g_hv*V*H - g_hx*H*X^h_x/(X^h_x+a_hx^h_x)
    -> F; b_fi*(1-R)*I + b_fp*P - g_fi*I*F - mu_f*F
    -> V; g_vi*(1-R)*I - g_vh*H*V - g_va*V*A - g_v*V/(1+a_v*V) - mu_v*V
    -> DH; g_hx*H*X^h_x/(X^h_x+a_hx^h_x) - b_h*(1-R)*H*DH*(H-theta)/tot_cell
    -> E; b_ep*P^h_e/(P^h_e+a_ep^h_e) - b_ei*R*I*E - mu_e*E
    -> B; b_b + b_bp*W*P*(b_0-B) - mu_b*B
    -> K; b_kc*C^h_k/(C^h_k+a_kc^h_k) - g_ki*R*I*K - mu_k*(K - b_k)
    -> P; p_0*(g_pv*V/(a_pv+V)+g_pi*DI)*(g_p + b_pg*G/(a_pg+G)) - mu_p*(P-b_p)
    -> W; b_wo*O/(a_wo+O)*P - mu_w*W
    -> G; b_go*W/(a_go+ W)*O + b_gk*W/(a_gk+W)*K - mu_g*G
    -> O; b_op*P^h_o/(P^h_o+a_op^h_o) - mu_o*O
    
    # initial conditions
    NB = {hs_neutro_blood}
    N = {hs_neutro}
    M = b_m
    L = b_lh*(1-R)*tot_cell
    T = 0
    X = 0
    A = (b_a + b_ab*B)/mu_a
    C = 0
    I = 0
    H = tot_cell
    F = b_fp*b_p/mu_f
    V = V0
    DH = 0
    E = b_ep/mu_e*b_p^h_e/(b_p^h_e+a_ep^h_e)
    B = (b_b+b_bp*b_p*W*b_0)/(b_bp*b_p*W+mu_b)
    K = b_k
    P = b_p
    W = b_p/mu_w*O*b_wo/(O+a_wo)
    G = (b_go*W/(a_go+ W)*O + b_gk*W/(a_gk+W)*K)/mu_g
    O = b_op/mu_o*b_p^h_o/(b_p^h_o+a_op^h_o)
    end"""
    return model_string


def get_pop_scale_factor(tot_ec=2.5e5):
    """``ImmuneModelLib.get_pop_scale_factor`` (eta = s_v)."""
    return tot_ec / TOT_EC_ODE


def get_homeostatic_pops(tot_ec=2.5e5):
    """``ImmuneModelLib.get_homeostatic_pops``: calibrated organism-scale homeostatic
    populations scaled to a patch of ``tot_ec`` epithelial cells."""
    f = get_pop_scale_factor(tot_ec)
    return {"M": f * 21347.2655837073, "K": f * 225.999183404974,
            "P": f * 2064.80195826911, "NB": 0.0, "N": 0.0}


def scaling(num_epithelial, *, s_to_mcs=60.0, cell_volume=25.0):
    """The cellularization scale factors the source passes to both generators
    (``ImmuneModelSteppable.generate_ode_model_instance`` / ``SimDataSteppable.start``)."""
    return {"scale_time": s_to_mcs / 24 / 60 / 60,
            "scale_vol": get_pop_scale_factor(num_epithelial),
            "scale_loc": 1 / TOT_EC_ODE / cell_volume,
            "scale_cell_vox": cell_volume}


def spatial_model(num_epithelial, *, v_ini, s_to_mcs=60.0, cell_volume=25.0):
    """Antimony text of the hybrid model for a patch of ``num_epithelial`` cells."""
    hs = get_homeostatic_pops(num_epithelial)
    return immune_model_string(tot_ec=num_epithelial, hs_macro=hs["M"], hs_nk=hs["K"],
                               hs_apc=hs["P"], hs_neutro_blood=hs["NB"], hs_neutro=hs["N"],
                               v_ini=v_ini, **scaling(num_epithelial, s_to_mcs=s_to_mcs,
                                                      cell_volume=cell_volume))


def reference_model(num_epithelial, *, v_ini, s_to_mcs=60.0, cell_volume=25.0):
    """Antimony text of the full 20-variable reference ODE at patch scale."""
    hs = get_homeostatic_pops(num_epithelial)
    return immune_model_string_ode(tot_ec=num_epithelial, hs_macro=hs["M"], hs_nk=hs["K"],
                                   hs_apc=hs["P"], hs_neutro_blood=hs["NB"], hs_neutro=hs["N"],
                                   v_ini=v_ini, **scaling(num_epithelial, s_to_mcs=s_to_mcs,
                                                          cell_volume=cell_volume))
