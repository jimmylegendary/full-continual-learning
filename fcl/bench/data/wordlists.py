"""이름 검사에 쓰는 단어 목록.

- `common_words()`: 영어 단어. Debian 패키지 wamerican의 american-english에서 4글자 이상
  소문자 단어를 그대로 뽑은 목록이다(출처 기록과 저작권 고지가 `resources/`에 있다).
- `common_names()`: 흔한 사람 이름. **직접 적은 목록**이다. 빈도 순위나 외부 통계에서 가져오지
  않았고 빠진 이름이 있을 수 있다.

목록은 패키지 안의 파일을 `importlib.resources`로 읽는다. 실행 중에 host의 사전을 읽지
않는다. 빈도 순위는 쓰지 않는다.
"""

from __future__ import annotations

from functools import cache
from importlib import resources

RESOURCE_DIR = "resources"
WORD_LIST_FILE = "american-english-4plus.txt"
LICENSE_FILE = "wamerican.copyright"
PROVENANCE_FILE = "wamerican.provenance.json"

# 영어권과 그 밖의 흔한 이름과 성. 4글자 이상만 적는다: 이 저장소가 만드는 이름은 4글자 이상이다.
_COMMON_NAMES = """
aaron abby adam adele adrian agnes aidan aiden aisha akira alan alba alberto alec alex alexa
alexis alice alicia alina alison allan allen alma alvin amal amanda amara amber amelia amina
amir amira amos amrita anders andre andrea andrew angel angela anika anita anna annie anthony
anton antonio anya april arash ariel arjun arlene arnold arthur arun asha ashley astrid audrey
austin autumn ayesha barbara barry beatrice becca bella benjamin bernard bertha beth betty
beverly bianca bill billy blake bonnie boris brad bradley brandon brenda brent brett brian
bridget brooke bruce bruno bryan bryce caleb callum calvin camila carl carla carlos carmen carol
caroline carrie carter casey cassidy catherine cathy cecilia cedric celeste celia chad chandra
charles charlie charlotte chase chelsea chen cheryl chloe chris christian christina christine
christopher cindy claire clara clarence claude clayton clement cody colin colleen connie connor
conrad cooper cora corey cory courtney craig crystal curtis cynthia cyrus daisy dale dallas
damian damon dana daniel danielle danny dante daphne daria darius darlene darrell darren darryl
dave david dawn dean deanna debbie deborah debra declan deepak delia delilah della denise dennis
derek derrick desmond devin devon diana diane diego dieter dinah dion dirk dmitri dolly dolores
dominic donald donna dora doreen doris dorothy doug douglas drew duane duke duncan dustin dwight
dylan earl eddie edgar edith edmund edna edward edwin eileen elaine eleanor elena elias elijah
elisa elise eliza ellen ellie elliot ellis elmer elodie eloise elsa elsie elton elvira emeka
emil emily emma emmett enrique erica erik erin ernest esme esther ethan eugene eunice eva evan
evelyn ezra fabian faith fanny farid farrah fatima faye felicia felipe felix fern fernando fiona
flora florence floyd frances francis franco frank fred freddie freya gabriel gail gareth gary
gavin gemma gene geneva geoffrey george georgia gerald geraldine gerard gertrude gianni gideon
gilbert gillian gina giovanni giselle gladys glen glenda glenn gloria gordon grace grant greg
gregory greta gretchen grover guadalupe gustavo gwen hadley hailey halima hana hank hanna
hannah hans harley harold harriet harry hassan hattie hazel heath heather hector heidi helen
helena henrietta henry herbert herman hilda hiram hiro holly hope howard hubert hudson hugh
hugo hunter ian ibrahim ida ignacio ilana iman imogen imran ines inez ingrid irene iris irma
irving isaac isabel isabella isadora isaiah ismael israel ivan ivor ivy jace jack jackie jackson
jacob jacqueline jada jade jake james jamie jan jana jane janet janice jared jasmine jason
jasper jaya jayden jean jeanette jeanne jeff jeffrey jemima jenna jennifer jenny jeremiah jeremy
jermaine jerome jerry jess jesse jessica jesus jewel jill jillian jimmy joan joanna joanne
jocelyn jodie jody joel joey johan johanna john johnny jolene jonah jonas jonathan jordan jorge
jose josef joseph josephine josh joshua josiah josie joy joyce juan juanita judah jude judith
judy julia julian juliana julianne julie juliet julius june junior justin justine kaitlyn kamal
kara karen karim karin karina karl karla kate katherine kathleen kathryn kathy katie katrina
kavya kay kayla keegan keira keith kelly kelsey kendall kendra kenji kennedy kenneth kenny kent
kerry kevin khalid kiara kieran kim kimberly kira kirby kirk kirsten kit kitty klara kobe kofi
konrad kris kristen kristin kristina kristy kurt kurtis kyla kyle kylie lacey lana lance landon
lara larry laszlo latoya laura lauren laurence laurie lavinia lawrence layla leah leander lee
leif leigh leila leland lena lennart lennox leon leona leonard leonie leopold leroy lesley
leslie lester leticia levi lewis lexi liam liana libby lidia lila lilian lillian lily lina
lincoln linda linden lindsay lindsey linus lionel lisa liv livia liz lizzie lloyd logan lois
lola lolita london lonnie lora loren lorena lorenzo loretta lori lorna lorraine lottie lotus
louis louisa louise luann luc lucas lucia lucian lucille lucy luis luisa lukas luke lula lulu
luna luther luz lydia lyle lynda lynette lynn lyra mabel mac mack mackenzie macy maddie madeline
madison mae maeve magda maggie magnus mahmoud maia maisie major makayla malachi malak malcolm
malia malik mallory mandy manfred manish manny manuel mara marc marcel marcia marco marcus
margaret margo maria mariah marian mariana marianne marie marilyn marina mario marion marisa
marisol marissa marjorie mark marla marlene marley marlon marsha marshall marta martha martin
marty marvin mary maryam mason massimo mathew mathias matilda matt matteo matthew maude maura
maureen maurice mavis max maxim maximus maxine may maya mayra meadow meera megan meghan mehdi
mehmet mel melanie melba melina melinda melissa melody melvin menachem mercedes mercy meredith
merle mia micah michael michaela michele michelle miguel mika mikael mike mikhail mila milan
milda mildred miles milo milton mimi mina mindy minerva minh minnie mira miranda miriam mirjam
missy misty mitch mitchell miyuki mohamed mohammed mohan moira mollie molly mona monica monique
monty morgan morris moses muhammad mukesh muriel murphy murray mustafa mya myles myra myrtle
nadia nadine nala nancy nanette naomi nate nathan nathaniel navya neal neda ned neha neil nell
nellie nelson neville nia nicholas nick nicole niels nigel nikhil nikita nikki nikola nils nina
nisha nita nixon noah noel noelle nola nolan nora norah noreen norma norman nova nuno nyla
obed octavia odette odile olaf oleg olga olive oliver olivia omar oona opal ophelia orlando
orson oscar osman otis otto owen pablo paige paisley paloma pam pamela pankaj paola paolo parker
pascal pat patience patricia patrick patsy patty paul paula paulette pauline pavel pax payton
pearl pedro peggy penelope penny percy perla perry pete peter petra petros peyton phil philip
phillip phoebe phyllis pierce pierre pilar piper pippa polly poppy porter portia pradeep prakash
prasad preston priscilla priya prudence quentin quincy quinn rabia rachael rachel rachelle rae
rafael rafaela rahul raja rajesh ralph ramesh ramiro ramon ramona rana rand randall randi randy
rania raoul raphael raquel rashad rashid raul raven ravi ray raymond rayna reagan rebecca rebekah
reece reed reena reese reeve regan regina reginald reid reilly reina remi remy rena renata rene
renee reta reuben reva rex reyna reynaldo rhea rhett rhiannon rhoda rhonda rhys ricardo rich
richard richie rick rickey ricki ricky rico ridley riko riley rina rinaldo ringo rita ritu
river rivka roan rob robbie robby robert roberta roberto robin robyn rocco rochelle rocio rocky
rod roderick rodger rodney rodolfo rodrigo roger rogelio rohan rohit roland rolf rolland roma
roman romeo romy ron ronald ronan ronda ronnie ronny rory rosa rosalia rosalie rosalind
rosamund rosanna rose roseanne roselyn rosemary rosendo rosetta rosie rosina roslyn ross rosy
rowan rowena roxana roxanne roxie roy royal royce ruben rubi rubin ruby rudolf rudolph rudy
rufus rui rupert russ russel russell rusty ruth ruthie ryan ryder rylan rylee ryleigh saad sabine
sabrina sacha sade sadie safa safiya saga sage sahil said sal salim sally salma salome salvador
salvatore sam samantha samara sami samir samira samson samuel sana sanchez sandeep sandra sandy
sanford sanjay santana santiago santo santos sara sarah sarai sasha saskia saul savanna savannah
saverio sawyer scarlet scarlett scot scott scotty sean seb sebastian sedona seema segun selah
selena selina selma semaj serafina serena sergei sergio seth severin seymour shad shade shafiq
shahid shana shane shanelle shania shanice shanna shannon shara shari sharif sharla sharon shaun
shauna shaw shawn shawna shayla shayna shea sheena sheila shelby sheldon shelia shelley shelly
shelton shemar shepard shepherd sheridan sherlock sherman sherri sherry sherwin sheryl shiloh
shirin shirley shiv shivam shona shoshana shreya shruti shula shyann siddharth sidney siena
sierra signe sigrid silas silvana silvia simeon simon simona simone sinead siobhan sirena skye
skylar skyler slade sloan sloane smith snehal sofia sofie sol solange soledad soleil solomon
sonia sonja sonny sonya sophia sophie soraya spencer spenser sriram stacey staci stacie stacy
stan stanford stanley star starr stasia stefan stefanie stefano steffen stella stellan stepan
stephan stephanie stephen sterling steve steven stevie stewart storm stuart suanne subhash sue
suellen suki sultan suma sumaya summer sumner sun sunil sunita sunny surya susan susana susanna
susannah susanne sushil susie sutton suzan suzanne suzette sven svetlana swati sybil sydney
sylvester sylvia sylvie symone tabitha tad taft tahir tahlia tai tain taj takashi takumi tal
talia taliyah tallulah tamar tamara tamera tami tamika tamir tammi tammy tamsin tan tanisha
tanja tanner tanya tara tarek tari tariq tarun taryn tasha tasmin tate tatiana tatum taura
taurean tavares tawanda taya tayla taylor teagan ted teddy teena tegan tejas telma temple
tenley teo teodora terence teresa teresita teri terra terrance terrell terrence terri terrill
terry tess tessa tevin thad thaddeus thalia than thanh thea theda theia thelma theo theodora
theodore theresa therese theron thomas thor thora thornton thu thurman tia tiana tiara tibor
tiffany tilda tillie tilly timmothy timmy timo timothy tina tinsley tino tisha titus tobias
tobin toby todd tom tomas tommy tonda toni tonia tony tonya tori torrey torrie tory tova tove
townsend toya trace tracey traci tracie tracy trang trant travis travon treasure treva trevin
trevon trevor trey tricia trinity tripp trish trisha trista tristan tristen triton troy trudi
trudy truman trung tuan tuck tucker tudor tuesday tula tulip tunde turner twila twyla ty tyler
tylor tyra tyrone tyson uchenna udo uehara ugo uli ulla ulric ulysses uma umar umberto una
upton urban uriah uriel ursula usha usman uta valentin valentina valentine valeria valerie
valery valkyrie vallie valorie van vance vanessa vania vanja vanya varun vasco vashti vaughn
veda veer veit velda vella velma venetia venice ventura venus vera verda verena verity verla
verlene vern verna vernell vernice vernon verona veronica versie vesna vesta veva vicente vicki
vickie vicky victor victoria vida vidal vidya vienna vijay vikas vikram viktor viktoria vilma
vince vincent vincenzo vineet vinnie vinny vinton viola violet violeta virgie virgil virginia
vishal vita vito vittoria vittorio viv viva vivek vivian viviana vivien vlad vladimir volker von
vonda wade wagner walden waldo walid walker wallace wallis wally walt walter walton wanda ward
warner warren washington watson waverly waylon wayne weaver webb webster weldon wellington
wells welton wenda wendell wendi wendy werner wes wesley west westley weston whitley whitney
whitman wiktoria wilbert wilbur wiley wilford wilfred wilhelm wilhelmina will willa willard
willem willette william williams willian willie willis willow wills wilma wilmer wilson wilton
windell windy winfield winford winifred winnie winona winston winter wira wisdom witold wolfgang
wong wood woodrow woody worth wren wright wyatt wylie wyman wynn xander xavier xena ximena xin
xiomara xochitl xuan yadiel yael yahir yahya yair yaisa yajaira yakov yaman yamilet yan yana
yancy yang yanick yanni yaritza yaroslav yasmeen yasmin yasmine yasser yates yazmin yeager yehuda
yelena yen yeshua yessenia yetta yevette yewande yiannis ying yoel yohan yolanda yonatan
yong yoon york yosef yoselin yoshi youssef yuki yukiko yulia yuliana yumi yuna yuri yusuf yuto
yvette yvonne zach zachariah zachary zack zackary zackery zaid zaida zain zainab zaire zakaria
zakary zaki zalman zamir zane zara zarah zaria zarina zavier zayd zayden zayn zaynab zeke zelda
zelia zella zelma zena zendaya zenia zeno zenon zephyr zeus zeynep zhang zhao zhen zheng zhou
zhu zia zibby zina zion zipporah ziva zlata zoe zoey zofia zohra zoie zola zoltan zora zoraida
zorion zoya zuleika zulema zuri zuzana
johnson williams brown jones garcia miller davis rodriguez martinez hernandez lopez gonzalez
wilson anderson thomas taylor moore jackson martin lee perez thompson white harris sanchez clark
ramirez lewis robinson walker young allen king wright scott torres nguyen hill flores green adams
nelson baker hall rivera campbell mitchell carter roberts gomez phillips evans turner diaz parker
cruz edwards collins reyes stewart morris morales murphy cook rogers gutierrez ortiz morgan
cooper peterson bailey reed kelly howard ramos kim cox ward richardson watson brooks chavez wood
james bennett gray mendoza ruiz hughes price alvarez castillo sanders patel myers long ross
foster jimenez powell jenkins perry russell sullivan bell coleman butler henderson barnes
gonzales fisher vasquez simmons romero jordan patterson alexander hamilton graham reynolds
griffin wallace moreno west cole hayes bryant herrera gibson ellis tran medina aguilar stevens
murray ford castro marshall owens harrison fernandez mcdonald woods washington kennedy wells
vargas henry chen freeman webb tucker guzman burns crawford olson simpson porter hunter gordon
mendez silva shaw snyder mason dixon munoz hunt hicks holmes palmer wagner black robertson boyd
rose stone salazar fox warren mills meyer rice schmidt garza daniels ferguson nichols stephens
soto weaver ryan gardner payne grant dunn kelley spencer hawkins arnold pierce vazquez hansen
peters santos hart bradley knight elliott cunningham duncan armstrong hudson carroll lane riley
andrews alvarado ray delgado berry perkins hoffman johnston matthews pena richards contreras
willis carpenter lawrence sandoval guerrero george chapman rios estrada ortega watkins greene
nunez wheeler valdez harper burke larson santiago maldonado morrison franklin carlson austin
dominguez carr lawson jacobs obrien lynch singh vega bishop montgomery oliver jensen harvey
williamson gilbert dean sims espinoza howell li wong reid hanson le mccoy garrett burton fuller
wang weber welch rojas lucas marquez fields park yang little banks padilla day walsh bowman
schultz luna fowler mejia davidson acosta brewer may holland juarez newman pearson curtis cortez
douglas schneider joseph barrett navarro figueroa keller avila wade molina stanley hopkins campos
barnett bates chambers caldwell beck lambert miranda byrd craig ayala lowe frazier powers neal
leonard gregory carrillo sutton fleming rhodes shelton schwartz norris jennings watts duran
walters cohen mcdaniel moran parks steele vaughn becker holt deleon barker terry hale leon hail
benson goodman barr christensen ford perry
ahmed ali khan hussain sharma kumar gupta yadav patil nakamura tanaka suzuki takahashi sato ito
yamamoto watanabe kobayashi kato yoshida yamada sasaki inoue kimura hayashi shimizu mori abe
ikeda hashimoto yamashita ishikawa nakajima maeda fujita ogawa goto okada hasegawa murakami
kondo ishii saito sakamoto endo aoki fujii nishimura fukuda miura takeuchi nakagawa okamoto
matsuda harada ichikawa huang zhou zheng zhao zhang wang wong xiao xie tang deng feng han jiang
liang liao lin liu luo peng shen song sun tan wei wu xu yan ye yu yuan zeng choi jung kang jeong
yoon cho lim shin seo kwon hwang ahn ryu hong moon son bae baek nam ko noh ha joo chung min
"""


@cache
def common_words() -> frozenset[str]:
    """4글자 이상 영어 소문자 단어."""
    text = (
        resources.files(__package__)
        .joinpath(RESOURCE_DIR, WORD_LIST_FILE)
        .read_text(encoding="utf-8")
    )
    return frozenset(text.splitlines())


@cache
def common_names() -> frozenset[str]:
    """흔한 사람 이름(직접 적은 목록), 소문자."""
    return frozenset(_COMMON_NAMES.split())
