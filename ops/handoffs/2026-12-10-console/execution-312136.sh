set -eu
cd /root/sovereign-router-v05/releases/policy-a29c0654
umask 077
cat > console.before.yaml <<'PREVIOUS_CONSOLE_42'
services:
  console-release-init:
    image: 192.168.0.28:5000/sovereign-router-console:910b9d0
    pull_policy: never
    network_mode: none
    read_only: true
    cap_drop: [ALL]
    security_opt: [no-new-privileges:true]
    user: "0:0"
    healthcheck: {disable: true}
    volumes: ["console-release-ed47b63:/release"]
    entrypoint: ["python","-c","import base64,gzip,hashlib,pathlib; b=gzip.decompress(base64.b64decode('H4sIAHUKGmsC/9V97XLbRrbgfz0Fhp4sAAukSFn2OLSgXEVWZlxxLK8kz0xKq2JBAChhRAI0AErW5WXVPsQ+4T7Jnq9udIOkLCeZ3dpUxSIa/XG6+/T5Po1Op3NW3KVlml3nzmkxr9PSKWZpGdVF6cRFXhWTtLe1dZpGSeXUN6lTcp0sv0tzqPPglPCqW+STh55zDu+LPIV6WX7tZLUTR7kT30T5NZYbzbeyyomcWVncZQl0dps+BE6UJw52A9Wg0vUNVa/SWQSwpFjFuS8zHNqD3/yzN3vwe1udTmcrm86KsnZuoupmkl3px2kU69/1dKJ+/6sqcvW7qNSvKo3LtG4ei/g2rfXT5wmM+EI91tk0Vb/n5QTG7JXp53la1Vvjspg6s6hGQByp8hEe+YVUhllVqXpLD6PP1RZXGUdVHc0y9fYneDz8+C5wTs0BpBKMWs1gl9JKVf/b+S/vT6UQ2yRZmcZ1U/JxEmX5efpFF8mot1me6E6ODs8P35/8dfTh8Jfjs8D5+d2Ht/BnnNbxzSiO6mhSXAfOtEjSyQjbbW0VVW8+japbr1/0//IXfyuBSk5I8/bgXZrfZWWR967T2ut8ejd6C/13Aqezg/U6vr/1zDmcTJwojtMKgKgcAqkWdEoR1ZxJUcwQNwDdAuf+JotvnDxNEycvaucqpcoMPeIeNOttJVcAgmxcD3A5h4XwCLIdpxPN65sevwRIMsDzqM6KfDSB0SbhB+ggANRN49tRFU3TEQ8c/hRNqhSmd9VLv6QxoHIVl9kMJgU4eHR6fHh+7Jwf/vj+2Hn3k/Ph5Nw5/ue7s/MznFgxhzl4WeK8+3B+/NfjU+fj6btfDk9/dX4+/jVwqmhSOz++P/kxcJLsGnaZHvw3j3UKm14BxBX1en78z3O7y7gqx1QMPwH2OtVDw3BpmqunxwcZR9lkDkjmeFH9tBaw0OOsnI42tISVgvVLxzJPbxZV1X1RJrwG/nDLgf/gHM7LXB3nHizyw6ypCugUA+55PrcJ8Z/AycMXu3959TpwyhD+mYUDwNDoyzSdhq/2ng/6u3vPn+/6W1vZmDCm2UGvc3b8/vjo3Bk4P52e/KL2quP3CN8BETyBSo0/GmeTFFBLoVKWZ3UWTbrqfYdqy0BWIxgzq+pKdbjSaY/o2qiG4+kJOerVxW2aj4BuVNE49V704bRgO8KY0MGDVwLpLKbe4BW/Maf27sPZ8ek5Lv+JRsK/H77/dHzmDYIfgh98wH2P16+1HwwPIj2D4/eqGlBdLboPYGxFsxmAIATKS4q4Qjjl8JQpFBjPwFVyoFi6xN8qyuw6y6GHzk1dz6rhzg5zh94kmufxTVxMJnBis7u0V5TXna24KG4zXPfOaPS3oqq7XLtD2DSLrlOvzuoJHtsir4FiAKB1VM+rcLfft/HKpJHeGDBy/08Aa/0wS4lNHOzjv84E+FaY5gf70xT2GdgYUOk6nNfj7uuDLS7MgTSEd1l6T1RTxg0791lS34RJepfFaZceAoUjVRxN0nDQOdgnYA8W9Gfp/JfTZsP7O1xja7+qH+DvsCyKerGAVSlK6OYmnabDJCpv33S7V9fDZ/1k8HIQwcMsytPJ8Nng9e7L3RieJ1meDp+9eLn3ai+Fx2mW18Nn0SB9EX8Pj7i3w2fpePxy/AIeq2IMj1d78as4Wi6fLxZXxZdulf0n0NThFWBFWnahZLm8KpKHxWIalbCBw/6bqyi+vYbtyJPhXVR6CJH/hiCVZxzGfzOGBRoOynS6M+i9fOm8g+Uqg+qhqtNpd54FVZRX3Sots/FyeQOIl5Y4vgxa18V0OJh9Ab48AXrH3eLc/DezKEkQQOwZz7z38u4+wAcesXsPq3pTD//S77+ZpDWM2a1mUYwtev3ddKoGc6ppNJmoWXUn6ZiBtSaCC2R3u9fvL5dTYKrY8gtv9/D1K2wo6wOsptBAxpNoOvOw32APwNxDMAGCwWJBncJap1JnF+vgVF70XtFkWsB3e/29lzAKLkL3hoEZ9AZq1L7Tdwa9FyVNcFdPqy5mQ+x5TW+7L7FuHt0tFklWzSbRw3A8Sb+8wX+692U0G+I/b67hB/Wr59TDWbzhrdqwR7KPZZRk82rYe90sj9pbAmoFkQibfYLKiRaLZsSXuNm9v+CfN4hd3SSNi5J4+DAH8tIekRqsbqX0PLzB0xfQ74uozKJuPC9LOMyXgIINTM92473B3mvpBoSQOl0uIzmU0i0eMJ9BgiZpSdtTjMdAPIY9QrdoOC7iedW9y6rsCghWls/mdavsag6LkrcKqxQJol24WAC1oDP+Qi/8s/E4ef361Rt5o0aHCstlDwhXmcVV0ItiXKyq2ezrMkve4D9wXKdQUqddmNh8mlfDMp2BCOEhJnfHWR3AJPGgwR9v0O9/FwwIj4PBuPR9QpAB4Z0a7CDJ7vSAuI8b9vmbcIj3Xh/+3q41pJPUzYiA5Hkgx3sNCjRtktVjOKDTF7yAg7hLiG4f/1cv++sOZnP6ey8IVeE4crs7RC/4m8+nQOriYR1dzSdRic8VgGIskrUv63DcrM4YrAnmCkYadXE1zHn2vueVAzGrwBXCjsaT4p4J17dsyauX1BNMCRGTSSHix5sGqkk0q2Bp5cdTlgS4Zw37QgsQTYBBDpE0N8TnFZOC7xsa9Ci7wA43I+Aa7JhEV+mk2Y2rCSiGyyUdWjmmcjBNBkCzJn6X5Tcwqfqb1nHPoq4mqXsK3MRsBcIW3BopdwUpiRJL3QuUgEJSeoDJXzZNsxyhBK5Ps4UjNC8rGG1WZMjBV2FiEsggPRsMdl8M0vaZWS7HRTnVIgSxbim8YDwNOzugZmZ559Jc193WoX/5rZzn0WXcAIAjS9ls7XL5H1NQrSOvgWwP6Y+/WBD/bFhmXhDTVGeq+4VOlWZoxEOIcqRStS2OGOeU92q53N9hkXBrn6serMiO1PbgPcnRzpEWpKEhvdjfkYb7KLiAvDtQgii8gd8iycITv98hsRgE5YBFapD9/wOE/940S5JJeh+VoGqgDA+qXVQ95LGDIjkPUXll+hlkchhWC+EVqg3RfUQWoskEa/j6VU/a9eYzULBSb9E5igAnu0cAE9CnzrCTF92qLkrQ2zv/pGIAtXsOuNs9mRGFozpVno3HUOU0HafAysvuR0CN+AHeoULfZeUD3qsOzkBlgnP60NSDSUTzCSx+GTsu0lv3jUMLzyXzHDWyLh8OeIWo02XUcVygCGMsK3GsKI9ThLjS3VxFVdqF4aSgs/RN/QSXYYvUGtHxaYV49QBJYPHggHlog+rhP56/qvi9BZ0WFHTSaLWh4B9/Oz49JuV//wfn5FTZBfZ/6AQe9NsdvO73A/yx9wJ1Ju4VLW9ho4rfRLsvXyE8PdbHKjLq8O8AdHutnPuwkV9EqZTZEehrNG8yVawDNUtChA3tg76pjysFG3psNGmz408f36J9Qnd3dnxO8w5/sHuGyQbQu28tPw4HPW8ZuIx7a2wCDg0roDCVzFqCUL7zJ9DKWbMtytVqcrS6SGs7tGBAYzN48abjX/QvsXUHjhagIPH5HSAj9/ddwi3QnHlxk04za4F5saQS1Mtgja8e6jQqy+hBloonMkaT7s08vwX0IcBAo0+jqWmNgInBGB5242/jL6rvH7wefL/b1FodV40NOwCzS6SZuaiL2+Edzg+BuA3uEARl96TheijbAN7AWYWDEnZA4pwAUezAvgOFnFaevxSiQ8sopJlNSfR7RHtkK/pkFVgxcHcCdx8rOyD23RRJOCuq2mnR/IN9YvsHn0AfRS1/n1gAK/xzKXOQkscFiMppbZSiITgr0wTIJvchXX0Uy4p0RcxWWVu4Y/1kdSyaiDYvrRmAGfPBGc4xy/d35Hl/B6d54CpyjRM1lq5BbypB/B6KkVmW8S6awJMm1voUmAYurrOCkCt2Zq/zLoe6wJ2xm06w13/hK4oWfhM905ZFPspRrQnYC6BfvoZuHaVBC5j33Lc7smx9gKQH4aD/lAmdlw9OdA3FiM1j4K8OSD5oFIbZ7X7f2OmC9MsMGHCahGtAogpi9N1ogDQXHL0aPcQOYLsjIbDyh/eCT4i2RiKRCchmp+HwkTSZlRXydvw/hZ1/Qaso76ynrKZFUW+EmBTRnEgkVfZg9SQCgnZxraAhUDE4h5FzU6bj5tjpJd3fiQ5cQJIBd0VW0HCDTXT3ccOn5gIKzOAHsX16LbZG/a7nYMHGsZFj4v9+I8OEbb8LnLpO8EJhPIk5oJGPmG0q7kk9ByBRjmCxQuLBOCqscHheztMAJSz0kPETSjEVkMawg4bZuO4E6HSCleyskSUMwmkd/ATmf1VEZbLm8I+QCYamBGJiocV6Zaw1s+ZtbaYuDiaCICt42wAOUcBNVnSf1Tct31oPHtGMzMLmcGcHuFJv8Op1rw//vhp+v/fq5Y701AnIRwf0Pnzpw3COcpTZXAxFtypU78jc7Ym3AP/xFVcSLk3VvQa5ifxW4aJTKRYzElCrUV0kEUqRsqiVwwWBUZc2vKl5To9r6sGxhUVLy9F8BtWO5cmBp4b78mkODX6MnBYBRuJEgNtTB/JRVyG+6JUsgpCdfuBbtUQgoMpAG1pCAP6HAg1QvdR6IewMGgE5VRLOogO9w3N7AOKaCCSt5uoIPLULrHYZGlQLC4K+vw16VVQziBeDywb+GPC6Ci8urRWhRjRSM6SSMOyhaaT2ePbqiIIcdj6BOgc0De0eHZwStUJH5gdyYE6q1Bl3FlQ6DHr98bKzbhHCcNOmr6wJAR52fhHDlarcWaloAoPnFgFa7c6azAlpNM08wnDAU+icjMf0ympPy9wDAoOC37izn2R3B/tJfbAgGEGHhN/7SXKgzAlYgrIL1uusMAp3P5k48QSYV9hRZ/nA3Xbd3r8KkFFoMH+7A81BIWXWUD40E1I+GBZYhMwAzRYHridd8rDplzid1Y53cnaMUmfg/B2nS7/91S47+7MDiZBQ9kK0kxZlVGaTB2feoEBvf2cmwFnsT1prottBgzOR5G0ZZBu3Hx1KIzHWeYDem6VVJK/Q54EpUt6ATp7mjE+kWPEedhZAseHwLTu2uAjNnyAvQq22wAhFa5iG6E6rbGOcpRM4jY8Ikqge4gHdIOIw+AH3I7oUTI/EG/93iJ9P1JotVfRRRt9mecTtkxRl+RbD/wbmvoanU4yEcpIioCp4A6XHtLTiTUirakJEzj8Kwn86fU+/tlp8mdSqVVwcCsOugOJHPGjoXOi1h8mXKbbA2I5T+sUBP8iOYf0rlD6RzsRE5RIOIako9Eek3q7EgKQYGZTHaQ9kV7P/GaxGll9jf8cAxRRjg4TlwlpUNb44YsTh3h1sASIq0v4oZ0sexxrNazozyHSdq3kCGNUerLgCsfguusqAfT3wFO5w7tc4al1G43EWY/EJkD4YLc9qUPzzaxpL4qSUOEBD8ljzCoiBHoq5E1DVW1zLTofJ3LiRjBewhXhoARGK/Lqx08nzPlrzgbamNRAfLMZHEp7XEnkEDTpE6Yh85dwOWaG5qxa2ufs3uwcnKiasLopJtb8DRUjoFaUWDAFK7WzLZLahIdF4l7EJSZ2osuz/H2rpDxt4BBWxDOM0R2S2hIVxHdMrF3aQoHZcJB3QzglDR94wo3LdNj1YWdAFd71s2BQumT1vstHisIrbRqiiNMxIw81g68XV4sWF5+64gXsiB8n1AyhQYW8VvPmof9MrPj1QTpzCkUd6BfQY6kYTbPUBzhUfHX4nvwP3F6NQTgoNwr+oOJ5ksExY+Uh+UbGF6giy9UxVQGHB2CpseqZ++pf+NmwzLJTa5rSKo1nKmmgrmqeeTnryGpBXqgSf50XNNNDnHsh75InRDJlJZffjGojHLquDfWoDf7AV/CmNTYKdr28OFjLwFx92Gp5d2qwvuEkyEk0EWuJr7gXNUkZH7mq/SavfxOwXIFd9ukIS7qVcBqMB4C8Dbx4WHV7JQqc1f4xe7IHIm1Qexde5O7q2G2D1bYAQ6ri+Gb7jX7CYrSRNVyGCnBjBoUseH5DnDo3vjclTBjf5OgjbYqUGQQJWxK65whld5owuc8YtkBbJgQQ6CzVzr8viszt0VSwQRjdiEcoBOxQ8lO3cDTSuc5tpBpgUTVrNpLS3rgX31GrAhTTSSoMkTWdVmt62mqhiamS3iIG3XZVR1WqhittgLbe2JKZyFKOnA6gdaHG0C/OrSRariEuvMT5b9UkWcoF3ZhMX1KEDsqMBNypApMtib1U2slpfuBjG5jIbkjehFekp+q49pjhnsG2oIkIJhLA9/PaLV/2+xVCkvmlfV51jfwpilOulxSZp3l4gW6hvZPlA5Ht/2BitG4sIkERu7vprAAICk6aWaTRQ9HsISBZqDGw2h6L+zPOjjo6cEoYyB7kO9HVPucHM+fsEmBonWCy5QJ1RLBCHCspW4WJqvHaZDU0dskoqKuKW6TUCCqQcQZxeuKp39zIM1W+2HRTsRAsNQsdFzqLDju40IeXwtmkp+mFnqQniLRJEbifkj9wOFaqpibewIPgKxEsRuFFwD0Ub0kZ1BcA+gyaWByk9WMhkUDCi96s28xugyrL8K4qQcltV4YV3G8gy4whucOsHbuDIEjUbABpGDfvqNpvGcqYbXFz6vuqCvajASP/3//xfwFzd4y8gjTjv3nLw7DUoBQnJNuypoV0WMv2hAASXyiD8xjey3wCdsbyCXcqu4fPplnDIsbtAkw6xoaXQGLUCCi9pdPktI3+0KxrqLgFQ32SVjuh3V3RfLemoDlzSfUG7hYVGFXd2sGD4lj3nrJiXcToUGQdI7V3POZToVdEPSGWYZBFGvos/pMknuMMYQnGgkS7ubrNQccESEiweSlG0j+6J7I97JDPTm3MqGCgLfcmyiG/RjkaYM6mHLl2jIaN2bJKHtlF1HbXghQjXng4mzrg2VSiqn7fhdHE3igDhiiRPa0I0g2cs7dyAJDaLNYTraJl9hMilyO8vbi8vOtx959LX2K7wCzdYvTbKoZXQmk/5bV7cg6LNc4cXgcCGP5uzqSgOipwyh0mU4867vr92ojZxvAXy468QMB5UDtZGinmwuH2MCmoRSNYRhr1KQwpIBv3qCANxzDQZSWGAvlj/2uzD1Pi3Q112Dqj7b7QS/U4Cy0O2Ojn8+A5NRAKJcmSu84Vi2IHlBi3G41bfswNMOMKKQHrmVYr5QzEo5gUolLAaQj2cc6RMFNUEB/k2RTMo7MEYpDGsrYwHiG9VdMevoU+iG4pJnKsaynYhnbcZBqaBbKR8FZM8i2ZsI+FTmqkSRA5+xPOSKtLMZgx5V6GeapM01T9qejaN9hoC6iOB08xFeAqUHfORaQrew9moFK3bJvQBikfalvOhUEK913LMoElJvfsbLNQkLQ39vpQ3yjniYXRM8Dwqr6tV6RRtA6b90W1jc5vSXqV/EJUdP2adfMwkyVQFjxFTleFGI6RrGiHdxgipphhKX7NmT10dhqNewk8qVxkZCkxNKBBeoDKavCizKh6V5mcvq6IqzjLPtwth2XLGrdXNafNyPFWKkyMqnzGNiJxqPiOPRNJAhecnRV4Dr3kR1DHDhRAVgTOD+JDZ49Puhi28k01vKOmFGu4yEL0+XLiHc6CRZfafJBCAVvZjCptYOu42WnNdkCxAYYBiM+yGFOjAxfCP7uE1gA3vdRwJ2/Ex9AzTI3cGvb679B91XF7Ns0kyQjUTptUcI580T09qBcpjOdjVLsu2z+4BFX9yWLKzcreP/xlOO+2wo5r+AVfoD8soA5LSKEXeiufFEM2zxJQBDIOD6lZpjThcVmU5yExATL1pkGQwK9pqs5jxFnr1A8BZXxbLctxk2jmwquYphPBNn4yQsj9a+zE9PiyW4nICdCAri4zA65UmPUdLiBhniWmuyTpx0xAlgbBeeJlJiknSzkjCacgzS9xvtaFcpkXVAJRLS9PV5nzEmXTVb4WTcLe9xV5/MGyObpn+izQ5SpzEg0jUyKgA4kGWJiJv49vd783maAKHIdF6FwG/nWbIztE0kPTcJe1I2kPXeTA2x+SFI5CdBVdY9oBiojlsJvrWGgX+5/SBf2CUZ0unXzvfIy0qSayJQyqKoSNoWKIcdk8FxgizRfmh10D0BOIng9vKgbLRGvyKiyx7wmc2JLgtw8JvtShsVhK0mKr0eZH5OgeYfKu5bCOwbv+/MAHIPJTSH3PYb9VW/M+Ahsc3Sg4zovM+a1FWwPjsozTbisX7vWaDn7IJ5eg9YjAQOhpY8wzaKgjoKSKDuRu1rIYeSKnUIqT7UksciTYnKHKLazKaV8lolpajaQYMiXiaVYmtE1+rRT60EREo8sq137PCnSYjsULyW39lU3GGHmOzrD9U0LJPaK0Uc5HPvRh0/HExSUBMQTWNF9UovVw9ouIGEXFbncJthUrbDV0XIwgp+Oi5YzF4PQ035Oz3vHtnylJwxBsBv94RIv55Z/CLNi2oJ3TDpI61iH+XdXN43dZaGJSd3rJOctka6+Q3Eg1B1VhQtdGa4wZNK7FdSVEC9PRhVIPwnhLeNFasX8VuFCukSafZfDqKJpPinniYMmG5qwNVgMAZOuRG8QSlM0DHRm3C4RFTXNQNhBfGLRavl2kNPihPlyCErqq3mCto7Sdw3+IkHZ6k8+nsreNFoNLUdEGFT3tJcyNXmADeFcAbQrp+P21Pm7mr1pvfs6nm3G1HnqxACwZLC9XJ2NdlNI7yaG029k7ngJzef+U6TUhLo5+KN2+awhqOxFQnCqnMB7Tlkzwlt9hMqdRDlG+AU0dMkh0UKZwCODdJN8rih959uh4Eq1C7nlK9MatnpqO+WuadRljAztFyLoj/XAiZDEAo18iDiKggaV6wZ/8a++NhcEuuL8giDLv93+hvE25GUwcBVd4P6U/gTtPpFWLH8GJ6aUfrUc88mC33c096oP8Km0HX1lNDXG5jTf1k1eUZgBYxBRnTu25ka3khAV3cpYVYXIG3l13UoxhodYYeoapxW/CSBxyxNZTtmOeJuTfUFe3PZjQR1I/yB2SphoXcEBqoH2Om/nAlLBEVDBE9vBUVZ6U9ZoWEk2h6lURONvSyHqxFhZod0kSYZg0EjxQDP8h8O+QwzNHhypFqFzkPkovkvi0QyHiyh6SV5GzlxMXSDh4OnCpB720DaIZRYtxLiC2VVADQ2V3gsqsNXeDUhwALmi4A4avCHa6FqrvgSksjKIb8m3jliztsrn/xpDOeN+5RNGPagp6ER1bZEHisJj6tAGFOe2wSatwhztGQcpD7iJ/FeCUl7S5EaoKaeslIfzF8NqoKdKsCkdwhbcRFU3ApK/zMIc6eOFcgkQBhmuckLiUBkii8/ygFKbSqeSN7zTno4ap7Bp7FQ2LENKFLHTyKvO5CzUUXB2ZVqNL3tz2zGhUFwtft9CYa3GJJKs7E4EVyrp/s/gwQEbgINOH6W5UX9vWixShcDW9Q6v+DALouuuGprl9milZ4jfBEtQjEDJXqjddbVfNJzSwHzw9IiT3hb6bhDoPIEfxGglX0llzkfDS+NMEhuhYu0Zf1Bgk/4HtSvskp++Wio9p3Lh/TzqyKK5qaDaSYIPGKqCe5hbGmMeJ6J4j3nO+VAho0cf8tLl7+gzYDuy2CB1DhdL7qGFZ8bb2qh1lGeAuQnMpvwDLsJNjr7ykPGoaqPxIMYN3IZYcHNOiyMVCgmUb4CMPG8S50IJAwbvYcw1rk4UXcSN5Ne9py3G/cUtpLJDvEIy5FGG95J/Xrdd2pdB9YAsA1rSaM3YX28y0dwCgDkQiNSPFQNVhboNRaOYPVjaKyHIRPOsuGSH0q+op6dMGcU0bCzppZBzicQZ99XaDIc1OiOM0lEeuGtxhKDi2+LCSanECkpBgbILZjSpdzv/u1+920+13ifPe34XegatLrSRFHE3qvKJO0Rn7AGaxYLAxPXikdbc7OVXfLModiBLwiH4ws4isH+hEo4JyF/Fj2HFbE7dgApxiPke6RjG/cKJgUKWcozAGAh7TuwY7wRYIg/NMOofyFBka8SxAW5wYUgiu8yAzFMbG8AoDQCpsb5tShs2B8wtACWEzs09D+jWj9HEMRSRniPPmPHDuMhgjZKPgLKoe+ns500ZGfzfJfI8+4AhX61rlHSSCjCwrRv6jtDWgXwYsTkUTRnYhXKClcz9Hk2iTrr7VDfpW66JyCNbEPJ6RRsaAXuDj847aLxsBxrFFUXIS4ZqDrPXO6v/M/RwWYbv18/Ovo7OTo5+PzsHV5oNu8Alh2ynm+o2+DxF9VD69tVLqnfgVaTIVR10Zkme2u4csee/zHk6fDn0afPrz7J/li2GZga2Vc1iOwyXHj7fb9dTXU3YMN8P76jvIEr0MgCSiZT2eVhlvnJG5fuf8jd+3mNAPpAz3ceHOb55ZXrniRZpOH1Yyf1WBSqkhCFeb44L0+o76+BaCdKrM2U0aF17nFrTukqxJBfsY67tDljRgZYUPukndJXRio/P/6CrrGTEA5EQ73iEefaDWdqbrA05Tj5aAFnKeoxpScutLmgG9OLl65vvD3Jhm3O1xNNn653gf+x2cPP5I5rK9hbCUKr4CGW/Fotu3KAm5IDpb+aFPNUFDUC9Jk1LpxAfbTk9hj0KP5dstAkoqYVyqnMrfHLOOPJ2fnATO0SOd/aszYmKn0SIKrHS7w1YymzTEDzRWWRj5TE0HQpCA/IbFpU0yBfZtFkzslEd7qnkeMoJikCDwqOgHejGPecoGFm/ETmULontuHUHWNsTebMuR7btO9LX255ygYyNXDui+VvljiBUKNaKC8rmv4I8oBGNCT6EhDsvojxEsRFZqUEJz1snPwI/zRBkz0eG4CkvLSaR05kMrDrbPj32G4p8Rb4QOM7G5tHb795d2H0U/vjt+/Dd3Nl0RECSzhaCU8Kk/v9Q0R0NvHw7Ozf5ycvtX9sXLzazEvV9b2j7+QAmbz8fTkx/fHv5yp6P6MkRQBB25Ae6wlvklR3DqT7DZFZ6yEiDnea6T0U7So4N2bEZCjsgpQeqLbkiq/p+LtRVjVHgPoX4IDtdCp6+aMOKO6AFaUFASKiJfQcxqVwEbpQmoJao3q1T7WsDLqhpqhYR39PApf53mOJgPVFq8BAvQcKbaomtGVskC5J/pCYxwFxDfdUi2g3v9HltEQq6m6OPi5I93BSMUACBw6ZU1HBkDvq+25Gkyf/P3G9KW9NQsdE2A3Nqevh20c8pyueH+Di1KmKJ7IGi5VeopJs+xzpxCPSCpXEJ8qjekHPKiE/XF0QA8lxoYFYSDQwwgQyNNr1dxdBf1tDFTRAmcAMtAM5sfAA003dk3/XPo2mRWr5a27SvXthcI+aaESjnxESsjuECB3DonBNkG0l2vbpZvadW2nprDIFPQyjN1irQwtVvaIfJ0RaHygNLqW/VBnhpkWRFX4BzgpTbKuU89E5WnG3qZERR1MqV6QWnAgVEXcU1hvdnCYyJzopiEVCMOpok2AqDaCsYK5dghNeI/apNUY7ogvwie1UVFOHTmvrtpXrrM1q0sTsZYYCzYv728JgURuFLK08JvwHQNn3KU91Ndwm/dVbZDNrVuYu2TG/FKJOGQ25iSYr8Sxbw4G2xzWvlnn0QFJvhpe7t1gg1Hj35KrthD4C5emd9nMH40naQi8CteS6CjZ0lQ+ly5VRpkzkmaozoXLos1lkxaCtKVxCbFc9I2Goluy/lFEgjIS3WqDIhcrWNDi1WwkzFq5l7ATI9yF5hhIL5M0v65vdMCAlI4BudOSok71K4E/4NWlena/fd/3vxZ7r8KQHjV0r9khdXHTXROL3yIVEQWxPxqEbx/bHeztYGEKi8u1AfJrbdyGgNWO3Dq6KQrSb1RdPb2nRebbAflPicM3Bc1Vyc/s+7QlgTgegxRNAmKxGBCE1FC+EEKiPab6PfgLQxZeWl0vbMF2qa31sL68Kesj8lHYw8P0R+KJnMQ4ylmWFMTB3xpxPsKqonIhwYfpXVbMq2/GHuzyN2PPwUJNfhUVNi3nKd1X2YZ4ZWkp/146tzLvSYJqTg8+GdLJN82dhY9HZt9Gs9+lOm2+XO+UhaBSLue310IlpEgl9A1AT91SfzaH40oV62GLMlnsmljTxmQlRugzvWBkSc5TTDwhbwB/ascgnHKGKjGKiVIhhT1HSyxamJGUFt7X6ED5rmGP+NM9m6Jf22wagV2XifIz5Si8VwT/J4vGv48qBXGymoOiDMuIL9uIXduETZaEzo1xK+l6Wf5iESCPSBdsAxKxpW1QMoUTI0idqwX1HJDCkkPTxDT3cMnFrvB4Uh/CFWPKik3TNPOoQk4WCVYlPAGQO1eg8FMrW8TsdSVlRIzHIctmeo2CpurQjn2HMXWtMCQRwx1KL0T03EtryLWJKE8WGZVtmy8uBRoZWslQtvz+I9HQwrHl+Fnjhv0GUXODZWitrLmNgDXpKS1dTYf9m2ORTWzsKrai3bNLIAu4BA/kBSLlGtXqDbYspKZNn3Dyr0IWAEU7u1dGCnfttgk1FjqerLAfarkCMg6zdNZA7pm0Rr0XbtiB7jqXfCOTUa0TdECW6/j+0pcpEfm1EKjRilfQiAUEdYZbGjmJpkzweZ7v6t+kxD5RCzFthgsBzEAP305XWxX8bL0YChThamts5m0HLRLnSkePDEVCiDkUFvyWoaSjR4YSu4YdMYRF2Mm6rOd/B0UmrG3jh6bPj2GY/1t2/lsp0wYtXlN/K41RMZA/VJu3g6Bbpgk9URTSvi6LaROHEsTYSmCLYkdyCdO/z7JsjobXIOma3mDXsBMr07G/GQIkoZvFQMAa1lZD6PfpUPDVtZsFUHKF/L5RRfAUa1JjaFoRzjcd4LUIKCRAyyv/d06w+N5GWRKMAkvA+ndIV8bEvyZhwa5YjCqnW7mahhg9AmX+PuwThvem93+yGRtuNLV4RAbREnCTP3suvL3BiHlFdvS12M2XygGaJU00fH2fxWlvI8nSx7jl6lICDn1Q7ysflZPL9dX35OhufWz2gziizUv2B53AM3zUuGiB+n7cN92+uH+A/ncDYaQDCkTacdvf4ANaP8/pfrZpVqGBfFTcyiVjT6aMuCHq0nYtnTkcOqPhu0fvEeMsXimoDbh/QDyM3OC2dQSr/deT03fHZyGGJicYqwOCZFXkfL8bBdwGsATjMoK/kyK/7sY6YAcv7KPb31TAPh3qEYZJe1P+9pQkkAWSDCZPdNFTIk+NG/6Mbr4HEf4G+EUWY4gJBRYdUyhTKpcyUv8UvVbGO0rt7c0etPudew+ndKerMZAFkW9UHWHKaajDxalofYqb31yTpRvqCE2rs4sNSXJWDpHnmSB1uQP/+ebG21zluTHUtrW02HZD4t2lvzPAsBv8XxJoAOoH6z695l7eviJd7p/7rvXuIBxosub+Wd88vDteuraTWr3r7cEro3m/15dbf406r7C5ff2NXC1oXclAZVbQeAxrcF2UDxIhTjgMW59N59Mh6ArhC2vbqQhIUt/GSCoeYLGFMVTcD9RNm7rWN3qZ+Fo1glJdoNAcvKF6JcCzfs0TIByWr6HhczDwg5fS5xNPV+ipPu6Cvh8M+goFOLSFvpbhPfmoKhLH66HBUwUInwR30RAScJtED5vcBa6/Pntns2fFcHLEwKjUsf08jzgNTUUqq2VtAtr4Ern1eaXWLQe4R+uzZQEyjxoQf6Rf+zQ/ekUAmdkVVLCvsHE1b6jJUWml2/ZFupQC+4w/1tEGsmUC9Xh6rt+Qs/YoVq6P91upfdClVQl0DrPvP5K4QvoHqAPDF5dWWindtb6S8Ky6JrqGgPnG7+cKS5+ce8zvNaZE9bckJ+OQAcPDwFKcEk7y8tvSLuIw1NSjSXyI216E2CYrBpWwxhDjvNxMa6gT+RxTp5DyhItJcb9ktWKB/y6FKTCtXjaxOPwhAPzNc6T3wYQvI73w3F8Y8+VgeANUZl9ikqscCU2pkXB4EiXMeEJ5m7JjJIE0COXayNbHpifGlcvtthY2ui3kpNb0GbBEbnBe24eFw66N0tzHB16/QstBFclS6qdBIi8bJYE+E9ccMFDQJZ+n5GtdNc6QeRCUYmDMZu4O39ySJV9pdbDaKItvrQ8YIDQw/JBe6Cv33R8pkgVfOPqaaLHRYenFLrmz5I3j8UYvuvRucLn0bcKKoLZHOFJJbPRyZRQstUcJnAUfanrVv2zO9ZKmv9DsOlg2l2Rr0KhVC7RqPp1GyIGbc4JZ/PhlQhK6rQ9eEPz+Gkuq7oVSBdQ1eGwkdKZpih/quEGXqlKZDE9IHN2lUW0mCNAnO9QV45gcHjS5AVrqdX6ChVbXOJJr6Aa9lTPrLhVKQaxAvcgx8ZxlduJfpjjPZ7Ti9jUt2VV6g8k3MCCc4AJ02PJriQPqOmh9G5mIcNutvKvzqLolqmO7FRWZe8TBvGCKpr2JR9EknmPa7EoS1bZsxzYvrfYkkU/PuGgBp41p9+ZxH7trkWj9TQtSJGkugft3iphtX7vwByhtub6bG3rj6L4UqZTHf0EF8jlijzT2OKLwwIA2U+249hKSo4RusEuhMxW2iR5AdPRFNWaUJFkijWIMucWgufiGjqm6rog0VL4+HPTXrZ+Pjz8en45AhT8MKcFyNcVCV8AcC4YbE/QOP348Pfn74fuzR9vpWpSgIZvSXF8uyZv+1n//dPzpePTx8K/H4e5Lla+BQ9GX5z38mFEgX2BcvRC4nSSKtR9JCF2XtSA9yRCiHM/zkWCkfEyek6RsVYLLGvUKXdzN5zN3OQkJ+6I0puYUom/2N6ZukcMibVJ5JXRoDIy5upGgIDOfS79Q8TqAXZOJikZlcOCIYTITKB9oJk/oWJw1KVZ06XuZAj7Tm9O0y3lWgaMKsQKsx2ilEhBgQNZ4Mq8y9FkEreQT7FYCTwP3J76eCU8DETTq1WofUHz5GM21eXWv7so3w08D923GEadcY92QCX8GFIf8R5TV6j58/twgOqE5OtSSX0uRfll4KnlplT1FSZmlyqAzJE9VxrYaq8w03PALE1SpdH+D0WkoJRjBYDJZs1xCWikH0UoKWv3SkdrtRvgw8IWqXrTSNa3kS0qXW20A3Jyl1B7e8VJ6vuRlbhjbxlK62l6larIPFETPpMBjY/Etb+0ZO+Mz4SzwXC1B4KBDsRxq/6Tc0brsOR+RHBJmVijQONFVgbltCwOYDr6pOyAmDtFKYhxb9d+2t3qrGzpAGUHp+wtHjARHvO+nxlZ/KGqdMidfLlUXK7utC2KaLz34dkwyl67Lyf9sXxn2W3xF0NEco70aCmzwgR2XXjPtxn2Xr4piLuoiktAAycKhIJymF80OmitVVrOJqXeEsH3dUyx9m8UUO6PGFEsNgXIpn0D9klrKFH7ToU6sbySpb1yzRDNdZMv2pWGxuLX9Zcf6BMgh81HHqEdslmoe8CcgGlXB+kRE3I4vQ6Ds97qr5qWoxhcdAn/DO9aW9MuNEBifoP1Sd+josZN+Xad4XtDy0IzZfMoiC2K+1gu/2I5oRnt6MWyYuuZUdE/bhtvbDDHlG65wUyF/1MfGvHzCA+N2QAqUDL3Hvqalz9iKk/MpnxzBz4wIetAnRvD5o47KlAIiHfwFEou48FdKmgxc3cDIw9Vlko2rn8/V148Cpmz8Ys3HTBa0KMtNnx6xAdoUG6gvQwahgfl2Rnnf669EdtcpYbIZooOZwioGut0zfzZIcIYXt4Ue1iddyqjMQglf32zkh6OPdRoBZKAIoVKG98xxrrZWNlFdE9agJGV0bWI6UM+xFsM9zLUALZF8WaVG9mrOV8Mu6ez4K8DgDZ/sFEdp/l1NSUKoMJZJlkd0yYjYHVrjXuGJwGgldckY9JZW1v0jaFcQ/mhMRfFI4tt0NoFTy7oGrStpAiLIlBSPpuKmRdCcZmSiJmgiERDZxcAmtThaA9UA2l7P5sNFon0azG6bdnnblME5UpBunEPZ1Q028ic4mnUXqgiLIjtKIxCt6VSDfEWX+3+lZ60+md1v4+JvM4HbZpRu+dwfY+XpaPUu0P8/wxfNWX7NsU5peeEiNmWGuC0zPCZ5LOUiDFhskCHuzO+JC5Dy0QvOXiDFSS7umrp8NKkyAXJpcawNgYgNV1ChPo2OvzYMkYEbtv39JOAqRLKc/hne8187kxQREx0AfKXdugDEjfnst6DohhfRE4Qwip1ryU8M8qWEVfFHLR9C3ayHCwgHaDzOvnhur57OZKt13R7ZKlj5Nu4vQKi2LxY02PA2cEE8HuZot9Yh9TKy3+4vvoFF8PrFq709H+/YqhtTChzmim4DzPliQPx4NX/SD21nFHPNCi7ebkcJG57uN9BzWhcD1tqc5p5QhtKgdD3nXCw2jGF0CQMKopLg3DPDA/8PoJnyqWWVAAA=')); assert hashlib.sha256(b).hexdigest()=='7fcbc190d95543004c77b228e8e33b454da76f65ccb0e2f39c71ac3404e8300c'; p=pathlib.Path('/release/router_ui.py'); q=p.with_suffix('.tmp'); q.write_bytes(b); q.chmod(0o444); q.replace(p)"]
  console:
    labels:
      org.launchcollective.console.revision: "ed47b63c45dd72e9e1ff5c125e3f3665aac77b09"
    depends_on:
      console-release-init: {condition: service_completed_successfully}
    image: 192.168.0.28:5000/sovereign-router-console:910b9d0
    pull_policy: never
    container_name: sovereign-router-console
    user: "0:0"
    restart: unless-stopped
    read_only: true
    cap_drop: [ALL]
    security_opt: [no-new-privileges:true]
    environment:
      PYTHONPATH: "/console"
      PYTHONDONTWRITEBYTECODE: "1"
      TZ: "America/Denver"
    healthcheck:
      test: ["CMD","python","-c","import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/login',timeout=3)"]
      interval: 20s
      timeout: 5s
      retries: 3
    ports: ["192.168.0.166:6086:8080"]
    volumes:
      - console-release-ed47b63:/release:ro
      - console-data:/data
      - discovery-output:/discovery:ro
      - keywriter-socket:/run/keywriter:ro
      - /root/sovereign-router-v05/state/registry.json:/inventory/registry.json:ro
      - /root/sovereign-router-v05/state/clients.json:/inventory/clients.json:ro
      - keeper-data:/keeper:ro
      - keeper-requests:/requests
    tmpfs: ["/tmp:mode=1777"]
    working_dir: /release
    entrypoint: ["uvicorn","router_ui:app","--host","0.0.0.0","--port","8080","--no-proxy-headers","--no-access-log"]
  keywriter-init:
    image: 192.168.0.28:5000/sovereign-router-console:910b9d0
    pull_policy: never
    network_mode: none
    user: "0:0"
    read_only: true
    cap_drop: [ALL]
    cap_add: [CHOWN]
    security_opt: [no-new-privileges:true]
    healthcheck: {disable: true}
    entrypoint: ["python","-c","import os; os.chown('/run/keywriter',10001,10001)"]
    volumes: ["keywriter-socket:/run/keywriter"]
  keywriter:
    image: 192.168.0.28:5000/sovereign-router-console:910b9d0
    pull_policy: never
    container_name: sovereign-router-keywriter
    user: "10001:10001"
    restart: unless-stopped
    read_only: true
    cap_drop: [ALL]
    security_opt: [no-new-privileges:true]
    mem_limit: 128m
    pids_limit: 32
    environment:
      PYTHONDONTWRITEBYTECODE: "1"
    depends_on:
      keywriter-init: {condition: service_completed_successfully}
    entrypoint: ["python","/console/keywriter.py"]
    healthcheck:
      test: ["CMD","python","/console/keywriter.py","ping"]
      interval: 30s
      timeout: 5s
      retries: 3
    volumes:
      - /root/sovereign-router-v05/secrets:/keys
      - keywriter-socket:/run/keywriter
    networks: [router-internal]
  keeper-init:
    image: 192.168.0.28:5000/sovereign-router-console:910b9d0
    pull_policy: never
    network_mode: none
    user: "0:0"
    read_only: true
    cap_drop: [ALL]
    cap_add: [CHOWN]
    security_opt: [no-new-privileges:true]
    healthcheck: {disable: true}
    entrypoint: ["python","-c","import os; [os.chown(p,10001,10001) for p in ('/out','/keeper','/grade-in')]; os.chown('/grade-out',65534,65534)"]
    volumes:
      - discovery-output:/out
      - keeper-data:/keeper
      - grade-in:/grade-in
      - grade-out:/grade-out
  keeper:
    image: 192.168.0.28:5000/sovereign-router-console:910b9d0
    pull_policy: never
    container_name: sovereign-router-keeper
    user: "10001:10001"
    restart: unless-stopped
    read_only: true
    cap_drop: [ALL]
    security_opt: [no-new-privileges:true]
    mem_limit: 768m
    pids_limit: 128
    environment:
      PYTHONDONTWRITEBYTECODE: "1"
      PYTHONUNBUFFERED: "1"
      TZ: "America/Denver"
    depends_on:
      keeper-init: {condition: service_completed_successfully}
    working_dir: /console
    entrypoint: ["python","/console/keeper.py"]
    healthcheck: {disable: true}
    tmpfs: ["/tmp:mode=1777,size=256m"]
    volumes:
      - /root/sovereign-router-v05/secrets:/run/provider-keys:ro
      - /root/sovereign-router-v05/state/registry.json:/inventory/registry.json
      - discovery-output:/out
      - keeper-data:/keeper
      - keeper-requests:/requests:ro
      - grade-in:/grade-in
      - grade-out:/grade-out:ro
  grader:
    image: 192.168.0.28:5000/sovereign-router-console:910b9d0
    pull_policy: never
    container_name: sovereign-router-grader
    network_mode: none
    user: "65534:65534"
    restart: unless-stopped
    read_only: true
    cap_drop: [ALL]
    security_opt: [no-new-privileges:true]
    mem_limit: 512m
    pids_limit: 64
    environment:
      PYTHONDONTWRITEBYTECODE: "1"
    depends_on:
      keeper-init: {condition: service_completed_successfully}
    working_dir: /console
    entrypoint: ["python","/console/grader.py"]
    healthcheck: {disable: true}
    tmpfs: ["/tmp:mode=1777,size=64m"]
    volumes:
      - grade-in:/grade-in:ro
      - grade-out:/grade-out

networks:
  router-internal:
    name: sovereign-v05-internal
    external: true

volumes:
  console-release-ed47b63: {}
  console-data: {}
  discovery-output: {}
  keywriter-socket: {}
  keeper-data: {}
  keeper-requests: {}
  grade-in: {}
  grade-out: {}
PREVIOUS_CONSOLE_42
cat > console.active.yaml <<'ACTIVE_CONSOLE_42'
services:
  console:
    labels:
      org.launchcollective.console.revision: "a29c065471f0da29ca2d0fe1c78b265f4e164066"
    image: 192.168.0.28:5000/sovereign-router-console:policy-a29c0654
    pull_policy: never
    container_name: sovereign-router-console
    user: "0:0"
    restart: unless-stopped
    read_only: true
    cap_drop: [ALL]
    security_opt: [no-new-privileges:true]
    environment:
      PYTHONPATH: "/console"
      PYTHONDONTWRITEBYTECODE: "1"
      TZ: "America/Denver"
    healthcheck:
      test: ["CMD","python","-c","import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/login',timeout=3)"]
      interval: 20s
      timeout: 5s
      retries: 3
    ports: ["192.168.0.166:6086:8080"]
    volumes:
      - /root/sovereign-router-v05/state/operator-policy:/operator-policy
      - console-data:/data
      - discovery-output:/discovery:ro
      - keywriter-socket:/run/keywriter:ro
      - /root/sovereign-router-v05/state/registry.json:/inventory/registry.json:ro
      - /root/sovereign-router-v05/state/clients.json:/inventory/clients.json:ro
      - keeper-data:/keeper:ro
      - keeper-requests:/requests
    tmpfs: ["/tmp:mode=1777"]
    working_dir: /console
    entrypoint: ["uvicorn","router_ui:app","--host","0.0.0.0","--port","8080","--no-proxy-headers","--no-access-log"]
  keywriter-init:
    image: 192.168.0.28:5000/sovereign-router-console:910b9d0
    pull_policy: never
    network_mode: none
    user: "0:0"
    read_only: true
    cap_drop: [ALL]
    cap_add: [CHOWN]
    security_opt: [no-new-privileges:true]
    healthcheck: {disable: true}
    entrypoint: ["python","-c","import os; os.chown('/run/keywriter',10001,10001)"]
    volumes: ["keywriter-socket:/run/keywriter"]
  keywriter:
    image: 192.168.0.28:5000/sovereign-router-console:910b9d0
    pull_policy: never
    container_name: sovereign-router-keywriter
    user: "10001:10001"
    restart: unless-stopped
    read_only: true
    cap_drop: [ALL]
    security_opt: [no-new-privileges:true]
    mem_limit: 128m
    pids_limit: 32
    environment:
      PYTHONDONTWRITEBYTECODE: "1"
    depends_on:
      keywriter-init: {condition: service_completed_successfully}
    entrypoint: ["python","/console/keywriter.py"]
    healthcheck:
      test: ["CMD","python","/console/keywriter.py","ping"]
      interval: 30s
      timeout: 5s
      retries: 3
    volumes:
      - /root/sovereign-router-v05/secrets:/keys
      - keywriter-socket:/run/keywriter
    networks: [router-internal]
  keeper-init:
    image: 192.168.0.28:5000/sovereign-router-console:910b9d0
    pull_policy: never
    network_mode: none
    user: "0:0"
    read_only: true
    cap_drop: [ALL]
    cap_add: [CHOWN]
    security_opt: [no-new-privileges:true]
    healthcheck: {disable: true}
    entrypoint: ["python","-c","import os; [os.chown(p,10001,10001) for p in ('/out','/keeper','/grade-in')]; os.chown('/grade-out',65534,65534)"]
    volumes:
      - discovery-output:/out
      - keeper-data:/keeper
      - grade-in:/grade-in
      - grade-out:/grade-out
  keeper:
    image: 192.168.0.28:5000/sovereign-router-console:910b9d0
    pull_policy: never
    container_name: sovereign-router-keeper
    user: "10001:10001"
    restart: unless-stopped
    read_only: true
    cap_drop: [ALL]
    security_opt: [no-new-privileges:true]
    mem_limit: 768m
    pids_limit: 128
    environment:
      PYTHONDONTWRITEBYTECODE: "1"
      PYTHONUNBUFFERED: "1"
      TZ: "America/Denver"
    depends_on:
      keeper-init: {condition: service_completed_successfully}
    working_dir: /console
    entrypoint: ["python","/console/keeper.py"]
    healthcheck: {disable: true}
    tmpfs: ["/tmp:mode=1777,size=256m"]
    volumes:
      - /root/sovereign-router-v05/secrets:/run/provider-keys:ro
      - /root/sovereign-router-v05/state/registry.json:/inventory/registry.json
      - discovery-output:/out
      - keeper-data:/keeper
      - keeper-requests:/requests:ro
      - grade-in:/grade-in
      - grade-out:/grade-out:ro
  grader:
    image: 192.168.0.28:5000/sovereign-router-console:910b9d0
    pull_policy: never
    container_name: sovereign-router-grader
    network_mode: none
    user: "65534:65534"
    restart: unless-stopped
    read_only: true
    cap_drop: [ALL]
    security_opt: [no-new-privileges:true]
    mem_limit: 512m
    pids_limit: 64
    environment:
      PYTHONDONTWRITEBYTECODE: "1"
    depends_on:
      keeper-init: {condition: service_completed_successfully}
    working_dir: /console
    entrypoint: ["python","/console/grader.py"]
    healthcheck: {disable: true}
    tmpfs: ["/tmp:mode=1777,size=64m"]
    volumes:
      - grade-in:/grade-in:ro
      - grade-out:/grade-out

networks:
  router-internal:
    name: sovereign-v05-internal
    external: true

volumes:
  console-data: {}
  discovery-output: {}
  keywriter-socket: {}
  keeper-data: {}
  keeper-requests: {}
  grade-in: {}
  grade-out: {}
ACTIVE_CONSOLE_42
sha256sum console.before.yaml console.active.yaml
